import 'package:intl/intl.dart';

import 'package:causeway_traffic/core/time_format.dart';

// Code-to-text functions (contract TF9-6). Every function returns the raw
// input for a value it does not know, so a new API value still shows.

final DateFormat _monthFormat = DateFormat('MMM yyyy', 'en_US');
final RegExp _yearMonth = RegExp(r'^(\d{4})-(\d{2})$');

String levelLabel(String? level) {
  switch (level) {
    case null:
      return 'no level';
    case 'LOW':
      return 'Low';
    case 'MODERATE':
      return 'Moderate';
    case 'HIGH':
      // The level HIGH is shown as "Heavy" in the whole app. The confidence
      // HIGH below stays "High".
      return 'Heavy';
    case 'SEVERE':
      return 'Severe';
    default:
      return level;
  }
}

String confidenceLabel(String level) {
  switch (level) {
    case 'HIGH':
      return 'High';
    case 'MEDIUM':
      return 'Medium';
    case 'LOW':
      return 'Low';
    case 'UNAVAILABLE':
      return 'Unavailable';
    default:
      return level;
  }
}

String directionLabel(String direction) {
  switch (direction) {
    case 'SG_TO_MY':
      return 'Singapore to Malaysia';
    case 'MY_TO_SG':
      return 'Malaysia to Singapore';
    default:
      return direction;
  }
}

String checkpointLabel(String code) {
  switch (code) {
    case 'WOODLANDS':
      return 'Woodlands (Singapore)';
    case 'TUAS':
      return 'Tuas (Singapore)';
    case 'JB_CIQ':
      return 'Johor Bahru CIQ (BSI)';
    case 'SECOND_LINK':
      return 'Sultan Abu Bakar Complex (KSAB)';
    default:
      return code;
  }
}

/// The short checkpoint name of dropdowns, chart legends and table columns.
String checkpointShortLabel(String code) {
  switch (code) {
    case 'WOODLANDS':
      return 'Woodlands';
    case 'TUAS':
      return 'Tuas';
    case 'JB_CIQ':
      return 'BSI';
    case 'SECOND_LINK':
      return 'KSAB';
    default:
      return code;
  }
}

/// A day-part band of the journey analytics, in the owner's 12-hour
/// wording: '16_21' -> '4PM-9PM' (hours of the Singapore day). The five
/// codes of the API are named here; this is a label of a code, not a
/// calculation. A code the app does not know is shown as it is, with '-'
/// for '_'.
String bandLabel(String bandCode) {
  switch (bandCode) {
    case '00_05':
      return '12AM-5AM';
    case '05_10':
      return '5AM-10AM';
    case '10_16':
      return '10AM-4PM';
    case '16_21':
      return '4PM-9PM';
    case '21_24':
      return '9PM-12AM';
    default:
      return bandCode.replaceAll('_', '-');
  }
}

/// The place name of a weather area of the journey context (JourneyWeather,
/// area_code).
String weatherPlaceLabel(String areaCode) {
  switch (areaCode) {
    case 'SG':
      return 'Singapore';
    case 'JB':
      return 'Johor Bahru';
    default:
      return areaCode;
  }
}

/// Whose holiday calendar an entry of the journey context is
/// (JourneyHoliday, country_code). Every stored Malaysian row is Johor's
/// calendar, so the word is "Johor", never "Malaysia".
String holidayPlaceLabel(String countryCode) {
  switch (countryCode) {
    case 'SG':
      return 'Singapore';
    case 'MY':
      return 'Johor';
    default:
      return countryCode;
  }
}

/// The weather word of the journey context (JourneyWeather, condition).
String weatherConditionLabel(String condition) {
  switch (condition) {
    case 'clear':
      return 'clear';
    case 'partly_cloudy':
      return 'partly cloudy';
    case 'cloudy':
      return 'cloudy';
    case 'fog':
      return 'fog';
    case 'drizzle':
      return 'drizzle';
    case 'rain':
      return 'rain';
    case 'thunderstorm':
      return 'thunderstorm';
    case 'other':
      return 'other weather';
    default:
      return condition;
  }
}

/// How the sender of a waiting-time report travelled (contract RP10-5).
String travelModeLabel(String mode) {
  switch (mode) {
    case 'car':
      return 'Car';
    case 'motorcycle':
      return 'Motorcycle';
    case 'bus':
      return 'Bus';
    case 'other':
      return 'Other';
    default:
      return mode;
  }
}

String levelUnavailableText(String? reason) {
  switch (reason) {
    case null:
      return 'no reason given';
    case 'no_camera':
      return 'no camera at this checkpoint';
    case 'no_confirmed_region':
      return 'no confirmed camera region yet';
    case 'no_recent_data':
      return 'no recent camera data';
    case 'incomplete':
      return 'not every camera region reported';
    case 'mixed_detector_versions':
      return 'the rows come from different detector versions';
    case 'score_not_available':
      return 'no congestion score for these rows';
    case 'no_thresholds':
      return 'no level thresholds are set';
    case 'thresholds_invalid':
      return 'the level thresholds are not valid';
    case 'regions_changed':
      return 'the camera regions changed';
    case 'rows_not_like_training':
      return 'the rows are not like the training rows';
    default:
      return reason;
  }
}

String trafficStatusText(String status) {
  switch (status) {
    case 'ok':
      return 'Counts from every confirmed camera region.';
    case 'incomplete':
      return 'Not every camera region has reported recently, so no counts are shown.';
    case 'no_recent_data':
      return 'No recent camera data, so no counts are shown.';
    case 'no_confirmed_region':
      return 'No confirmed camera region yet, so no counts are shown.';
    case 'no_camera':
      return 'No camera at this checkpoint.';
    default:
      return 'Status: $status';
  }
}

String historyStatusText(String status) {
  switch (status) {
    case 'ok':
      return '';
    case 'no_data':
      return 'No camera data in this window.';
    case 'no_confirmed_region':
      return 'No confirmed camera region yet.';
    case 'no_camera':
      return 'No camera at this checkpoint.';
    default:
      return 'Status: $status';
  }
}

/// Exactly the backend's REASON_TEXT (backend/app/ml/planner_rules.py).
String planReasonText(String reason) {
  switch (reason) {
    case 'no_forecast_yet':
      return 'no forecast has been stored yet';
    case 'forecast_stale':
      return 'the newest forecast is too old';
    case 'outside_forecast_window':
      return 'the stored forecasts do not reach this time';
    case 'no_usable_forecast':
      return 'the stored forecast gives no congestion level';
    case 'littles_law_row':
      return "only a Little's Law estimate is stored";
    case 'no_active_pattern_version':
      return 'no historical pattern is active';
    case 'synthetic_version_outside_demo':
      return 'the active pattern is synthetic and this is not demonstration mode';
    case 'real_version_in_demo':
      return 'the active pattern is real and this is demonstration mode';
    case 'no_paired_checkpoint':
      return 'no checkpoint with cameras is paired with it';
    case 'holiday_calendar_not_loaded':
      return 'the holiday calendar of that year is not loaded';
    case 'no_pattern_cell':
      return 'the pattern has no row for that day type and hour';
    default:
      return reason;
  }
}

String dayTypeLabel(String? dayType) {
  switch (dayType) {
    case null:
      return 'unknown days';
    case 'WORKING_DAY':
      return 'working days';
    case 'SATURDAY':
      return 'Saturdays';
    case 'SUNDAY':
      return 'Sundays';
    case 'PUBLIC_HOLIDAY':
      return 'public holidays';
    default:
      return dayType;
  }
}

/// A name for the forecast step, never a time from now (trap T10): the only
/// time shown for a horizon is its 'For:' line.
String horizonLabel(int minutes) {
  if (minutes == 0) {
    return 'Latest observation';
  }
  return '$minutes-minute forecast';
}

String trendLabel(String trend) {
  switch (trend) {
    case 'increasing':
      return 'Trend: rising';
    case 'stable':
      return 'Trend: steady';
    case 'decreasing':
      return 'Trend: falling';
    default:
      return 'Trend: $trend';
  }
}

String methodLabel(String method) {
  switch (method) {
    case 'lstm':
      return 'LSTM model';
    case 'random_forest':
      return 'random forest model';
    case 'historical_average':
      return 'historical pattern';
    case 'paired_estimate':
      return 'paired estimate';
    default:
      return method;
  }
}

String commuterTypeLabel(String value) {
  switch (value) {
    case 'daily_commuter':
      return 'Daily commuter';
    case 'frequent_traveller':
      return 'Frequent traveller';
    case 'occasional_traveller':
      return 'Occasional traveller';
    case 'tourist':
      return 'Tourist';
    default:
      return value;
  }
}

String travelPeriodLabel(String value) {
  switch (value) {
    case 'night':
      return 'Night (00:00 to 06:00)';
    case 'morning':
      return 'Morning (06:00 to 12:00)';
    case 'afternoon':
      return 'Afternoon (12:00 to 18:00)';
    case 'evening':
      return 'Evening (18:00 to 24:00)';
    case 'varies':
      return 'It varies';
    default:
      return value;
  }
}

String analyticsStatusText(String status) {
  switch (status) {
    case 'ok':
      return '';
    case 'no_data':
      return 'No camera data in these dates.';
    case 'no_confirmed_region':
      return 'No confirmed camera region yet, so there is nothing to count.';
    default:
      return 'Status: $status';
  }
}

/// The label of one analytics figure. `kind` is the API's
/// AnalyticsAnswer.kind (with underscores), never AnalyticsKind.path.
String analyticsFigureLabel(String kind, String key) {
  switch (kind) {
    case 'daily':
      return formatApiDate(key);
    case 'weekly':
      return 'Week $key';
    case 'monthly':
      return _monthLabel(key);
    case 'peak_hours':
      return '$key:00 SGT';
    case 'weather_impact':
      switch (key) {
        case 'rain':
          return 'Rain';
        case 'dry':
          return 'Dry';
        case 'no_weather':
          return 'No weather data';
        default:
          return key;
      }
    case 'holiday_impact':
      switch (key) {
        case 'public_holiday':
          return 'Public holiday';
        case 'school_holiday':
          return 'School holiday';
        case 'weekend':
          return 'Weekend';
        case 'working_day':
          return 'Working day';
        case 'calendar_not_loaded':
          return 'Calendar not loaded';
        default:
          return key;
      }
    case 'checkpoint_comparison':
      return key == 'all' ? 'All dates' : key;
    default:
      return key;
  }
}

String _monthLabel(String key) {
  final match = _yearMonth.firstMatch(key);
  if (match == null) {
    return key;
  }
  final year = int.parse(match.group(1)!);
  final month = int.parse(match.group(2)!);
  if (month < 1 || month > 12) {
    return key;
  }
  return _monthFormat.format(DateTime.utc(year, month));
}

String peakMeasureLabel(String measure) {
  switch (measure) {
    case 'mean_congestion_score':
      return 'Peak hours ranked by mean congestion score';
    case 'mean_vehicle_count':
      return 'Peak hours ranked by mean vehicle count';
    default:
      return measure;
  }
}

String weatherAreaLabel(String area) {
  switch (area) {
    case 'SG':
      return 'Weather area: Singapore';
    case 'JB':
      return 'Weather area: Johor Bahru';
    default:
      return area;
  }
}
