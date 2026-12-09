// Time formatting in Asia/Singapore, number formatting and the label
// tables (contract TF9-3, TF9-5, TF9-6; tests T9F-30 to T9F-32). Unknown
// input values are MADE-UP.

import 'package:causeway_traffic/core/labels.dart';
import 'package:causeway_traffic/core/number_format.dart';
import 'package:causeway_traffic/core/time_format.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('T9F-30 Singapore time', () {
    test('the four examples of TF9-3', () {
      // Rule (contract TF9-3): SGT is UTC+8, the zone is named.
      expect(
        formatSg(DateTime.utc(2026, 11, 21, 16, 20)),
        '22 Nov 2026, 00:20 SGT',
      );
      expect(
        formatSgClock(DateTime.utc(2026, 11, 21, 17, 29, 23)),
        '01:29 SGT',
      );
      expect(
        sgWallClockToUtc(2026, 11, 22, 1, 29),
        DateTime.utc(2026, 11, 21, 17, 29),
      );
      expect(
        toApiDateTime(sgWallClockToUtc(2026, 11, 22, 1, 29)),
        '2026-11-21T17:29:00.000Z',
      );
    });

    test('a local (non-UTC) DateTime is converted from its instant', () {
      final instant = DateTime.utc(2026, 11, 21, 16, 20);
      // Rule (contract TF9-3): the instant decides, not the wall clock.
      expect(formatSg(instant.toLocal()), '22 Nov 2026, 00:20 SGT');
      expect(toApiDateTime(instant.toLocal()), '2026-11-21T16:20:00.000Z');
    });

    test('toSgWallClock and a day change', () {
      // Rule (contract TF9-3): wall clock as a UTC-flagged DateTime.
      final wall = toSgWallClock(DateTime.utc(2026, 11, 21, 23, 59));
      expect(wall, DateTime.utc(2026, 11, 22, 7, 59));
      expect(wall.isUtc, isTrue);
      expect(kSgOffset, const Duration(hours: 8));
    });

    test('formatApiDate', () {
      // Rule (contract TF9-3, MD9-5): plain dates stay calendar dates.
      expect(formatApiDate('2026-11-16'), '16 Nov 2026');
      expect(formatApiDate('madeup'), 'madeup');
      expect(formatApiDate('2026-13-01'), '2026-13-01');
    });
  });

  test('T9F-31 number formatting', () {
    // Rule (contract TF9-5): formatting only, never a new figure.
    expect(formatMinutes(11.2), '11.2 min');
    expect(formatMinutes(13.0), '13.0 min');
    expect(formatPercent(0.4826388888888889), '48%');
    expect(formatOneDecimal(17.410903516991194), '17.4');
  });

  group('T9F-32 label tables', () {
    test('levelLabel', () {
      // Rule (contract TF9-6): known, null and unknown values.
      expect(levelLabel('LOW'), 'Low');
      expect(levelLabel('MODERATE'), 'Moderate');
      expect(levelLabel('HIGH'), 'Heavy');
      expect(levelLabel('SEVERE'), 'Severe');
      expect(levelLabel(null), 'no level');
      expect(levelLabel('MADEUP_LEVEL'), 'MADEUP_LEVEL');
    });

    test('confidenceLabel', () {
      // Rule (contract TF9-6): known values and a MADE-UP unknown value.
      expect(confidenceLabel('HIGH'), 'High');
      expect(confidenceLabel('MEDIUM'), 'Medium');
      expect(confidenceLabel('LOW'), 'Low');
      expect(confidenceLabel('UNAVAILABLE'), 'Unavailable');
      expect(confidenceLabel('MADEUP'), 'MADEUP');
    });

    test('directionLabel and checkpointLabel', () {
      // Rule (contract TF9-6): known values and a MADE-UP unknown value.
      expect(directionLabel('SG_TO_MY'), 'Singapore to Malaysia');
      expect(directionLabel('MY_TO_SG'), 'Malaysia to Singapore');
      expect(directionLabel('MADEUP_DIR'), 'MADEUP_DIR');
      expect(checkpointLabel('WOODLANDS'), 'Woodlands (Singapore)');
      expect(checkpointLabel('TUAS'), 'Tuas (Singapore)');
      expect(checkpointLabel('JB_CIQ'), 'Johor Bahru CIQ (BSI)');
      expect(checkpointLabel('SECOND_LINK'), 'Sultan Abu Bakar Complex (KSAB)');
      expect(checkpointLabel('MADEUP'), 'MADEUP');
    });

    test('levelUnavailableText', () {
      // Rule (contract TF9-6): every reason, null and a MADE-UP unknown.
      const table = {
        'no_camera': 'no camera at this checkpoint',
        'no_confirmed_region': 'no confirmed camera region yet',
        'no_recent_data': 'no recent camera data',
        'incomplete': 'not every camera region reported',
        'mixed_detector_versions':
            'the rows come from different detector versions',
        'score_not_available': 'no congestion score for these rows',
        'no_thresholds': 'no level thresholds are set',
        'thresholds_invalid': 'the level thresholds are not valid',
        'regions_changed': 'the camera regions changed',
        'rows_not_like_training': 'the rows are not like the training rows',
      };
      for (final entry in table.entries) {
        expect(levelUnavailableText(entry.key), entry.value);
      }
      expect(levelUnavailableText(null), 'no reason given');
      expect(levelUnavailableText('madeup_reason'), 'madeup_reason');
    });

    test('trafficStatusText and historyStatusText', () {
      // Rule (contract TF9-6): known values and a MADE-UP unknown value.
      expect(
        trafficStatusText('ok'),
        'Counts from every confirmed camera region.',
      );
      expect(
        trafficStatusText('incomplete'),
        'Not every camera region has reported recently, so no counts are shown.',
      );
      expect(
        trafficStatusText('no_recent_data'),
        'No recent camera data, so no counts are shown.',
      );
      expect(
        trafficStatusText('no_confirmed_region'),
        'No confirmed camera region yet, so no counts are shown.',
      );
      expect(trafficStatusText('no_camera'), 'No camera at this checkpoint.');
      expect(trafficStatusText('madeup_status'), 'Status: madeup_status');
      expect(historyStatusText('ok'), '');
      expect(historyStatusText('no_data'), 'No camera data in this window.');
      expect(
        historyStatusText('no_confirmed_region'),
        'No confirmed camera region yet.',
      );
      expect(historyStatusText('no_camera'), 'No camera at this checkpoint.');
      expect(historyStatusText('madeup_status'), 'Status: madeup_status');
    });

    test('planReasonText is exactly the backend REASON_TEXT', () {
      // Rule (contract TF9-6): the backend REASON_TEXT, word for word.
      const table = {
        'no_forecast_yet': 'no forecast has been stored yet',
        'forecast_stale': 'the newest forecast is too old',
        'outside_forecast_window':
            'the stored forecasts do not reach this time',
        'no_usable_forecast': 'the stored forecast gives no congestion level',
        'littles_law_row': "only a Little's Law estimate is stored",
        'no_active_pattern_version': 'no historical pattern is active',
        'synthetic_version_outside_demo': 'the active pattern is synthetic and this is not demonstration mode',
        'real_version_in_demo':
            'the active pattern is real and this is demonstration mode',
        'no_paired_checkpoint': 'no checkpoint with cameras is paired with it',
        'holiday_calendar_not_loaded':
            'the holiday calendar of that year is not loaded',
        'no_pattern_cell': 'the pattern has no row for that day type and hour',
      };
      for (final entry in table.entries) {
        expect(planReasonText(entry.key), entry.value);
      }
      expect(planReasonText('madeup_reason'), 'madeup_reason');
    });

    test('dayTypeLabel, horizonLabel, trendLabel, methodLabel', () {
      expect(dayTypeLabel('WORKING_DAY'), 'working days');
      expect(dayTypeLabel('SATURDAY'), 'Saturdays');
      expect(dayTypeLabel('SUNDAY'), 'Sundays');
      expect(dayTypeLabel('PUBLIC_HOLIDAY'), 'public holidays');
      expect(dayTypeLabel(null), 'unknown days');
      expect(dayTypeLabel('MADEUP_DAY'), 'MADEUP_DAY');
      // Rule (contract TF9-6, trap T10): a name of the step, not a time.
      expect(horizonLabel(0), 'Latest observation');
      expect(horizonLabel(30), '30-minute forecast');
      expect(horizonLabel(60), '60-minute forecast');
      expect(horizonLabel(120), '120-minute forecast');
      expect(horizonLabel(45), '45-minute forecast');
      expect(trendLabel('increasing'), 'Trend: rising');
      expect(trendLabel('stable'), 'Trend: steady');
      expect(trendLabel('decreasing'), 'Trend: falling');
      expect(trendLabel('madeup'), 'Trend: madeup');
      expect(methodLabel('lstm'), 'LSTM model');
      expect(methodLabel('random_forest'), 'random forest model');
      expect(methodLabel('historical_average'), 'historical pattern');
      expect(methodLabel('paired_estimate'), 'paired estimate');
      expect(methodLabel('madeup_method'), 'madeup_method');
    });

    test('commuterTypeLabel and travelPeriodLabel', () {
      // Rule (contract TF9-6): known values and a MADE-UP unknown value.
      expect(commuterTypeLabel('daily_commuter'), 'Daily commuter');
      expect(commuterTypeLabel('frequent_traveller'), 'Frequent traveller');
      expect(commuterTypeLabel('occasional_traveller'), 'Occasional traveller');
      expect(commuterTypeLabel('tourist'), 'Tourist');
      expect(commuterTypeLabel('madeup'), 'madeup');
      expect(travelPeriodLabel('night'), 'Night (00:00 to 06:00)');
      expect(travelPeriodLabel('morning'), 'Morning (06:00 to 12:00)');
      expect(travelPeriodLabel('afternoon'), 'Afternoon (12:00 to 18:00)');
      expect(travelPeriodLabel('evening'), 'Evening (18:00 to 24:00)');
      expect(travelPeriodLabel('varies'), 'It varies');
      expect(travelPeriodLabel('madeup'), 'madeup');
    });

    test('analyticsStatusText', () {
      // Rule (contract TF9-6): known values and a MADE-UP unknown value.
      expect(analyticsStatusText('ok'), '');
      expect(analyticsStatusText('no_data'), 'No camera data in these dates.');
      expect(
        analyticsStatusText('no_confirmed_region'),
        'No confirmed camera region yet, so there is nothing to count.',
      );
      expect(analyticsStatusText('madeup'), 'Status: madeup');
    });

    test('analyticsFigureLabel uses the API kind, never the path', () {
      // Rule (contract TF9-6, trap T16): underscore kinds only.
      expect(analyticsFigureLabel('daily', '2026-11-16'), '16 Nov 2026');
      expect(analyticsFigureLabel('weekly', '2026-W47'), 'Week 2026-W47');
      expect(analyticsFigureLabel('monthly', '2026-08'), 'Aug 2026');
      // The zone is named (hard rule 6).
      expect(analyticsFigureLabel('peak_hours', '07'), '07:00 SGT');
      expect(analyticsFigureLabel('peak-hours', '07'), '07');
      expect(analyticsFigureLabel('weather_impact', 'rain'), 'Rain');
      expect(analyticsFigureLabel('weather_impact', 'dry'), 'Dry');
      expect(
        analyticsFigureLabel('weather_impact', 'no_weather'),
        'No weather data',
      );
      expect(
        analyticsFigureLabel('holiday_impact', 'public_holiday'),
        'Public holiday',
      );
      expect(
        analyticsFigureLabel('holiday_impact', 'school_holiday'),
        'School holiday',
      );
      expect(analyticsFigureLabel('holiday_impact', 'weekend'), 'Weekend');
      expect(
        analyticsFigureLabel('holiday_impact', 'working_day'),
        'Working day',
      );
      expect(
        analyticsFigureLabel('holiday_impact', 'calendar_not_loaded'),
        'Calendar not loaded',
      );
      expect(analyticsFigureLabel('checkpoint_comparison', 'all'), 'All dates');
      expect(analyticsFigureLabel('madeup_kind', 'madeup_key'), 'madeup_key');
    });

    test('peakMeasureLabel and weatherAreaLabel', () {
      // Rule (contract TF9-6): known values and a MADE-UP unknown value.
      expect(
        peakMeasureLabel('mean_congestion_score'),
        'Peak hours ranked by mean congestion score',
      );
      expect(
        peakMeasureLabel('mean_vehicle_count'),
        'Peak hours ranked by mean vehicle count',
      );
      expect(peakMeasureLabel('madeup'), 'madeup');
      expect(weatherAreaLabel('SG'), 'Weather area: Singapore');
      expect(weatherAreaLabel('JB'), 'Weather area: Johor Bahru');
      expect(weatherAreaLabel('MADEUP'), 'MADEUP');
    });
  });
}
