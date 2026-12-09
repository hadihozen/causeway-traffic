// The words of the simple screens: label tables and AppTexts
// (docs/ui_simplify_proposal.md, section 2; test FA-09). Texts are typed
// literally, as they stand in the contract. Inputs such as 'MADEUP' and the
// figures passed in are MADE-UP.

import 'package:causeway_traffic/core/journey.dart';
import 'package:causeway_traffic/core/labels.dart';
import 'package:causeway_traffic/core/texts.dart';
import 'package:flutter_test/flutter_test.dart';

import '../helpers/samples.dart';

void main() {
  group('FA-09 labels', () {
    test('level HIGH is "Heavy"; confidence HIGH is still "High"', () {
      // Rule (contract 2.0, word rule): the level word changes, the
      // confidence word does not.
      expect(levelLabel('LOW'), 'Low');
      expect(levelLabel('MODERATE'), 'Moderate');
      expect(levelLabel('HIGH'), 'Heavy');
      expect(levelLabel('SEVERE'), 'Severe');
      expect(levelLabel(null), 'no level');
      expect(confidenceLabel('HIGH'), 'High');
      expect(AppTexts.levelChip('HIGH'), 'Congestion: Heavy');
      expect(AppTexts.confidence('HIGH'), 'Confidence: High');
    });

    test('the long checkpoint names: the two Malaysian names', () {
      expect(checkpointLabel('WOODLANDS'), 'Woodlands (Singapore)');
      expect(checkpointLabel('TUAS'), 'Tuas (Singapore)');
      expect(checkpointLabel('JB_CIQ'), 'Johor Bahru CIQ (BSI)');
      expect(checkpointLabel('SECOND_LINK'), 'Sultan Abu Bakar Complex (KSAB)');
      expect(checkpointLabel('MADEUP'), 'MADEUP');
    });

    test('the four short names', () {
      expect(checkpointShortLabel('WOODLANDS'), 'Woodlands');
      expect(checkpointShortLabel('TUAS'), 'Tuas');
      expect(checkpointShortLabel('JB_CIQ'), 'BSI');
      expect(checkpointShortLabel('SECOND_LINK'), 'KSAB');
      expect(checkpointShortLabel('MADEUP'), 'MADEUP');
    });

    test('bands, places and weather words', () {
      // R28 (owner's wording): the five bands in 12-hour labels. The API
      // codes stay 00_05 and so on.
      expect(['00_05', '05_10', '10_16', '16_21', '21_24'].map(bandLabel), [
        '12AM-5AM',
        '5AM-10AM',
        '10AM-4PM',
        '4PM-9PM',
        '9PM-12AM',
      ]);
      // A code the app does not know is shown as it is, never guessed.
      expect(bandLabel('MADEUP_BAND'), 'MADEUP-BAND');
      expect(bandLabel('06_09'), '06-09');
      expect(weatherPlaceLabel('SG'), 'Singapore');
      expect(weatherPlaceLabel('JB'), 'Johor Bahru');
      // Rule (contract 2.2.4): the Malaysian calendar is Johor's.
      expect(holidayPlaceLabel('SG'), 'Singapore');
      expect(holidayPlaceLabel('MY'), 'Johor');
      expect(weatherConditionLabel('partly_cloudy'), 'partly cloudy');
      expect(weatherConditionLabel('rain'), 'rain');
      expect(weatherConditionLabel('MADEUP'), 'MADEUP');
    });

    test('the fixed pairs of checkpoints', () {
      expect(sgCheckpointOf('CAUSEWAY'), 'WOODLANDS');
      expect(myCheckpointOf('CAUSEWAY'), 'JB_CIQ');
      expect(sgCheckpointOf('SECOND_LINK'), 'TUAS');
      expect(myCheckpointOf('SECOND_LINK'), 'SECOND_LINK');
      expect(crossingOfCheckpoint('WOODLANDS'), 'CAUSEWAY');
      expect(crossingOfCheckpoint('JB_CIQ'), 'CAUSEWAY');
      expect(crossingOfCheckpoint('TUAS'), 'SECOND_LINK');
      expect(crossingOfCheckpoint('SECOND_LINK'), 'SECOND_LINK');
      expect(checkpointsInTravelOrder('CAUSEWAY', 'SG_TO_MY'), [
        'WOODLANDS',
        'JB_CIQ',
      ]);
      expect(checkpointsInTravelOrder('SECOND_LINK', 'MY_TO_SG'), [
        'SECOND_LINK',
        'TUAS',
      ]);
    });
  });

  group('FA-09 AppTexts of the simple screens', () {
    test('times are Singapore time', () {
      expect(AppTexts.sgClock(kJourneyNow), '14:05');
      expect(AppTexts.homeClock(kJourneyNow), 'Wed 9 Dec, 14:05');
      expect(AppTexts.received(kJourneyNow), 'Received 14:05');
      expect(AppTexts.receivedDated(kJourneyNow), 'Received 9 Dec, 14:05');
      expect(
        AppTexts.forecastMade(DateTime.utc(2026, 12, 9, 6, 3)),
        'Forecast made 14:03',
      );
      expect(
        AppTexts.sgDayClock(DateTime.utc(2026, 12, 7, 5, 10)),
        'Mon 7 Dec 13:10',
      );
      expect(
        AppTexts.sgDateClock(DateTime.utc(2026, 12, 8, 5, 40)),
        '8 Dec, 13:40',
      );
      // 17:30 UTC is already the next day in Singapore.
      expect(AppTexts.sgDay(DateTime.utc(2026, 12, 8, 17, 30)), 'Wed 9 Dec');
      expect(AppTexts.apiDay('2026-12-08'), 'Tue 8 Dec');
      expect(AppTexts.apiDay('MADEUP'), 'MADEUP');
      expect(AppTexts.apiDay('2026-02-31'), '2026-02-31');
    });

    test('Home texts after the review of 9 December 2026: a time that is '
        'not on today\'s Singapore date carries its day', () {
      // The times of the samples: Wed 9 Dec 2026, 14:02 and 14:03 SGT.
      final measured = DateTime.utc(2026, 12, 9, 6, 2, 10);
      final made = DateTime.utc(2026, 12, 9, 6, 3);
      // MADE-UP clocks: the same Singapore day up to 23:59:59 (15:59:59
      // UTC), and the next day from 00:00:00 (16:00 UTC).
      final sameDay = DateTime.utc(2026, 12, 9, 15, 59, 59);
      final midnight = DateTime.utc(2026, 12, 9, 16);
      final threeDaysLater = DateTime.utc(2026, 12, 12, 1);

      // The helper: the time alone today or without a clock, else the day.
      expect(AppTexts.sgClockOrDate(measured), '14:02');
      expect(AppTexts.sgClockOrDate(measured, now: kJourneyNow), '14:02');
      expect(AppTexts.sgClockOrDate(measured, now: sameDay), '14:02');
      expect(AppTexts.sgClockOrDate(measured, now: midnight), '9 Dec, 14:02');
      // A time after "now" on another day is named with its day as well.
      expect(
        AppTexts.sgClockOrDate(midnight, now: kJourneyNow),
        '10 Dec, 00:00',
      );

      // R7, R15: the review's example, a forecast of Sun 6 Dec 09:12 SGT
      // read on Wed 9 Dec.
      expect(
        AppTexts.forecastMade(
          DateTime.utc(2026, 12, 6, 1, 12),
          now: kJourneyNow,
        ),
        'Forecast made 6 Dec, 09:12',
      );
      expect(
        AppTexts.forecastMade(made, now: kJourneyNow),
        'Forecast made 14:03',
      );
      expect(
        AppTexts.forecastMade(made, now: threeDaysLater),
        'Forecast made 9 Dec, 14:03',
      );
      expect(AppTexts.received(kJourneyNow, now: sameDay), 'Received 14:05');
      expect(
        AppTexts.received(kJourneyNow, now: midnight),
        'Received 9 Dec, 14:05',
      );
      expect(
        AppTexts.cardLevelMeasured(measured, now: midnight),
        'Level measured 9 Dec, 14:02',
      );
      expect(
        AppTexts.cardFromSource('Woodlands', measured, now: midnight),
        'From Woodlands 9 Dec, 14:02',
      );
      expect(
        AppTexts.cardFromSingaporeSide(measured, now: midnight),
        'From the Singapore side 9 Dec, 14:02',
      );
      expect(
        AppTexts.cardCameraDataAt(measured, now: midnight),
        'Camera data from 9 Dec, 14:02',
      );
      expect(
        AppTexts.chartTipMeasured('Woodlands', measured, 'HIGH', now: midnight),
        'Woodlands, measured 9 Dec, 14:02: Heavy',
      );
      expect(
        AppTexts.contextWeatherOk(
          areaCode: 'SG',
          temperatureC: 31,
          condition: 'rain',
          validAt: measured,
          now: midnight,
        ),
        'Singapore 31 °C, rain (9 Dec, 14:02)',
      );
      expect(
        AppTexts.contextWeatherOk(
          areaCode: 'SG',
          temperatureC: 31,
          condition: 'rain',
          validAt: measured,
          now: sameDay,
        ),
        'Singapore 31 °C, rain (14:02)',
      );

      // R30: camera rows of the source without a level are never worded
      // "From <source> hh:mm".
      expect(
        AppTexts.cardSourceCameraDataAt('Woodlands', measured),
        'Woodlands camera data from 14:02',
      );
      expect(
        AppTexts.cardSourceCameraDataAt(null, measured, now: midnight),
        'Singapore-side camera data from 9 Dec, 14:02',
      );

      // R0, L1: the line that stands in place of the figures while the
      // dropdowns differ from the journey that was checked. L2: the line
      // under the level chart for a vehicle other than the car.
      expect(
        AppTexts.homePendingSelection,
        'Press Check Waiting Time to see this journey.',
      );
      expect(AppTexts.homePendingSelection, contains(AppTexts.homeCheck));
      expect(
        AppTexts.chartCarsOnly,
        'Waiting times are estimated for cars only.',
      );
      expect(
        AppTexts.chartCarsOnly,
        AppTexts.totalReason('travel_mode_not_modelled'),
      );
    });

    test('counts and temperatures', () {
      expect(AppTexts.count(1500), '1,500');
      expect(AppTexts.count(96), '96');
      expect(AppTexts.temperature(31.0), '31 °C');
      expect(AppTexts.temperature(30.6), '30.6 °C');
    });

    test('the folded selection line', () {
      expect(
        AppTexts.journeySummary(
          travelMode: 'car',
          direction: 'SG_TO_MY',
          crossing: 'CAUSEWAY',
        ),
        'Car, Singapore to Malaysia, Woodlands and BSI',
      );
      expect(
        AppTexts.journeySummary(
          travelMode: 'motorcycle',
          direction: 'MY_TO_SG',
          crossing: 'SECOND_LINK',
        ),
        'Motorcycle, Malaysia to Singapore, KSAB and Tuas',
      );
    });

    test('the card and total lines', () {
      expect(
        AppTexts.cardModelEstimate('UNAVAILABLE'),
        'Model estimate, confidence: Unavailable',
      );
      expect(
        AppTexts.cardLevelMeasured(DateTime.utc(2026, 12, 9, 6, 2, 10)),
        'Level measured 14:02',
      );
      expect(
        AppTexts.cardFromSource('Woodlands', DateTime.utc(2026, 12, 9, 6, 2)),
        'From Woodlands 14:02',
      );
      expect(
        AppTexts.cardCopiedFrom('Woodlands'),
        'No estimate yet. Copied from Woodlands',
      );
      expect(
        AppTexts.cardTypicalWait(12, isFallback: false),
        'Typical past wait, 12 reports',
      );
      expect(
        AppTexts.cardTypicalWait(38, isFallback: true),
        'Typical past wait, 38 reports (all days at this hour)',
      );
      // Rule: generated demonstration values are never called reports.
      expect(
        AppTexts.cardTypicalWait(12, isFallback: false, synthetic: true),
        'Typical past wait, 12 generated values',
      );
      expect(AppTexts.cardFromPastDays(8), 'From 8 past days');
      expect(AppTexts.cardFromPastDays(1), 'From 1 past day');
      expect(AppTexts.cardBasisBadge('forecast', paired: false), 'Forecast');
      expect(
        AppTexts.cardBasisBadge('historical_pattern', paired: false),
        'Usual pattern',
      );
      expect(
        AppTexts.cardBasisBadge('forecast', paired: true),
        'Forecast, estimate',
      );
      expect(
        AppTexts.cardBasisBadge('historical_pattern', paired: true),
        'Usual pattern, estimate',
      );
      expect(AppTexts.totalTitle, 'Total Estimated Waiting Time');
      expect(
        AppTexts.totalReason('leg_unavailable'),
        'A checkpoint has no current forecast.',
      );
    });

    test('the chart texts', () {
      final at1435 = DateTime.utc(2026, 12, 9, 6, 35);
      final at1505 = DateTime.utc(2026, 12, 9, 7, 5);
      expect([0, 30, 60, 120].map(AppTexts.chartAxis), [
        'Now',
        '+30',
        '+60',
        '+120',
      ]);
      expect(AppTexts.chartLegendNoEstimate('BSI'), 'BSI: no estimate');
      expect(
        AppTexts.chartLegendCopied('BSI', 'Woodlands'),
        'BSI (estimate, copied from Woodlands)',
      );
      expect(
        AppTexts.chartTipMeasured(
          'Woodlands',
          DateTime.utc(2026, 12, 9, 6, 2),
          'HIGH',
        ),
        'Woodlands, measured 14:02: Heavy',
      );
      expect(
        AppTexts.chartTipLevel('Woodlands', 0, kJourneyNow, 'HIGH'),
        'Woodlands, now: Heavy (model)',
      );
      expect(
        AppTexts.chartTipLevel('Woodlands', 30, at1435, 'HIGH'),
        'Woodlands, +30 (14:35): Heavy (forecast)',
      );
      expect(
        AppTexts.chartTipCopied('BSI', 30, at1435, 'HIGH', 'Woodlands'),
        'BSI, +30 (14:35): Heavy (estimate, copied from Woodlands)',
      );
      expect(
        AppTexts.chartTipMinutes(
          'Woodlands',
          60,
          at1505,
          minutes: 18.0,
          lower: 9.5,
          upper: 26.5,
          level: 'MODERATE',
        ),
        'Woodlands, +60 (15:05): 18.0 min (model estimate, range 9.5 to '
        '26.5), Moderate',
      );
      // Rule (hard rule): a missing wait is words, never 0.
      expect(
        AppTexts.chartTipMinutes(
          'Woodlands',
          60,
          at1505,
          minutes: null,
          lower: null,
          upper: null,
          level: 'MODERATE',
        ),
        'Woodlands, +60 (15:05): no estimate, Moderate',
      );
    });

    test('the weather and holiday items', () {
      final at1545 = DateTime.utc(2026, 12, 9, 7, 45);
      expect(
        AppTexts.contextWeatherOk(
          areaCode: 'SG',
          temperatureC: 31.0,
          condition: 'rain',
          validAt: at1545,
        ),
        'Singapore 31 °C, rain (15:45)',
      );
      expect(
        AppTexts.contextWeatherOk(
          areaCode: 'JB',
          temperatureC: 30.0,
          condition: 'cloudy',
          validAt: at1545,
        ),
        'Johor Bahru 30 °C, cloudy (15:45)',
      );
      expect(
        AppTexts.contextWeatherStale(
          areaCode: 'SG',
          temperatureC: 31.0,
          condition: 'rain',
          validAt: DateTime.utc(2026, 12, 7, 5, 10),
        ),
        'Singapore 31 °C, rain (old: Mon 7 Dec 13:10)',
      );
      expect(
        AppTexts.contextWeatherUnavailable('SG'),
        'Singapore weather: not available',
      );
      expect(
        AppTexts.contextPublicHoliday('SG', ['Christmas Day']),
        'Public holiday in Singapore: Christmas Day',
      );
      expect(
        AppTexts.contextPublicHoliday('MY', [
          'Hari Hol Almarhum Sultan Iskandar',
        ]),
        'Public holiday in Johor: Hari Hol Almarhum Sultan Iskandar',
      );
      expect(AppTexts.contextNoPublicHoliday, 'No public holiday today');
      expect(
        AppTexts.contextHolidayNotLoaded('SG'),
        'Holiday calendar not loaded (Singapore)',
      );
      expect(
        AppTexts.contextSchoolHolidays(['SG', 'MY']),
        'School holidays: Singapore, Johor',
      );
      expect(
        AppTexts.contextSchoolNotLoaded('SG'),
        'School calendar not loaded (Singapore)',
      );
    });

    test('the analytics texts: counts stand next to every figure', () {
      expect(AppTexts.waitsCount(110, synthetic: false), '110 reports');
      expect(AppTexts.waitsCount(1, synthetic: false), '1 report');
      // Rule (contract 2.3): with demonstration data, "generated values".
      expect(AppTexts.waitsCount(110, synthetic: true), '110 generated values');
      expect(AppTexts.waitsFew(12, synthetic: false), 'few reports (12)');
      expect(AppTexts.waitsFew(12, synthetic: true), 'few values (12)');
      expect(
        AppTexts.waitsSumOfTwo(110, synthetic: false),
        'sum of 2 averages, 110 reports',
      );
      expect(
        AppTexts.waitsShare(0.25, 160, 288),
        '25% of 160 measured 5-minute periods (of 288)',
      );
      expect(
        AppTexts.waitsTipShare(
          '16-21',
          share: 0.62,
          levelBuckets: 1200,
          windowBuckets: 1620,
        ),
        '16-21: 62% of 1,200 measured 5-minute periods (of 1,620)',
      );
      // Rule (hard rule): a missing share is words, never 0%.
      expect(
        AppTexts.waitsTipShare(
          'Tue 8 Dec',
          share: null,
          levelBuckets: 12,
          windowBuckets: 288,
        ),
        'Tue 8 Dec: Not enough data (12 periods)',
      );
      expect(
        AppTexts.waitsTipObserved(
          '16-21',
          'Woodlands',
          minutes: 28.0,
          observationCount: 140,
          lowSample: false,
          synthetic: false,
        ),
        '16-21: Woodlands 28.0 min (140 reports)',
      );
      expect(
        AppTexts.waitsTipObserved(
          'Tue 8 Dec',
          'BSI',
          minutes: null,
          observationCount: 0,
          lowSample: false,
          synthetic: false,
        ),
        'Tue 8 Dec: BSI, No reports',
      );
      expect(
        AppTexts.waitsTodayShare(
          share: 0.25,
          levelBuckets: 160,
          windowBuckets: 169,
        ),
        'Heavy or Severe today: 25% of 160 measured 5-minute periods (of 169 '
        'so far)',
      );
      expect(
        AppTexts.waitsLatestReport(
          DateTime.utc(2026, 12, 8, 5, 40),
          synthetic: false,
        ),
        'Latest report 8 Dec, 13:40.',
      );
      expect(
        AppTexts.waitsLatestReport(null, synthetic: false),
        'No reports yet',
      );
      expect(
        AppTexts.waitsLatestCameraPeriod(DateTime.utc(2026, 12, 9, 6)),
        'Latest camera period 14:00.',
      );
      expect(AppTexts.waitsWeeklyTitle, 'Average Waiting Time - Past 7 Days');
      expect(
        AppTexts.waitsWeeklyLevelTitle,
        'Heavy or Severe Congestion - Past 7 Days',
      );
      expect(
        AppTexts.waitsShareSubtitle('Woodlands'),
        'Share of measured 5-minute periods at Heavy or Severe, Woodlands '
        'cameras',
      );
    });

    test('a title with "Waiting Time" has a congestion twin for levels', () {
      // Rule (contract 2.0, title rule): "Waiting Time" stands only above
      // minutes, so each such title has a title without it.
      for (final (minutesTitle, levelTitle) in const [
        (AppTexts.chartTitleMinutes, AppTexts.chartTitleLevels),
        (AppTexts.waitsWeeklyTitle, AppTexts.waitsWeeklyLevelTitle),
      ]) {
        expect(minutesTitle, contains('Waiting Time'));
        expect(levelTitle, isNot(contains('Waiting Time')));
        expect(levelTitle, contains('Congestion'));
      }
      // The Today card, for today and for an answer of another day.
      for (final day in [null, 'Tue 8 Dec']) {
        expect(AppTexts.waitsTodayTitle(day: day), contains('Waiting Time'));
        final level = AppTexts.waitsTodayLevelTitle(day: day);
        expect(level, isNot(contains('Waiting Time')));
        expect(level, contains('Congestion'));
        // The card that holds minutes and a congestion row has neither.
        final mixed = AppTexts.waitsTodayMixedTitle(day: day);
        expect(mixed, isNot(contains('Waiting Time')));
        expect(mixed, isNot(contains('Congestion')));
      }
      // The day-part chart carries one title in both bases (owner's
      // wording): it has no "Waiting Time".
      expect(AppTexts.waitsDayPartsTitle, 'Peak Hours');
    });

    test('analytics texts after the review of 9 December 2026', () {
      // R3: the mark names the weak checkpoint with its own count.
      expect(
        AppTexts.waitsFewLegs([('BSI', 4)], synthetic: false),
        'few reports: BSI 4',
      );
      expect(
        AppTexts.waitsFewLegs([
          ('Woodlands', 20),
          ('BSI', 1200),
        ], synthetic: true),
        'few values: Woodlands 20, BSI 1,200',
      );
      expect(AppTexts.waitsFewLegs(const [], synthetic: false), 'few reports');
      // R4/R21: a generated value is never called a report.
      expect(
        AppTexts.waitsRowShortest(synthetic: false),
        'Shortest single report',
      );
      expect(
        AppTexts.waitsRowLongest(synthetic: false),
        'Longest single report',
      );
      expect(
        AppTexts.waitsRowShortest(synthetic: true),
        'Shortest single value',
      );
      expect(AppTexts.waitsRowLongest(synthetic: true), 'Longest single value');
      final report = RegExp(r'\breports?\b', caseSensitive: false);
      expect(
        AppTexts.aboutReports(30, synthetic: true),
        isNot(matches(report)),
      );
      expect(
        AppTexts.aboutReports(null, synthetic: true),
        isNot(matches(report)),
      );
      expect(
        AppTexts.aboutReports(null, synthetic: true),
        isNot(contains(RegExp(r'\d'))),
      );
      expect(
        AppTexts.aboutReports(30, synthetic: true),
        contains("Fewer than 30 is marked as 'few values'."),
      );
      // R2/R17: waiting times of today in the level fallback.
      expect(
        AppTexts.waitsTodayFew(8, synthetic: false),
        '8 reports today. Too few in the past 7 days to show waiting-time '
        'charts.',
      );
      expect(
        AppTexts.waitsTodayFew(1, synthetic: true, day: 'Tue 8 Dec'),
        '1 generated value on Tue 8 Dec. Too few in the past 7 days to show '
        'waiting-time charts.',
      );
      // R19: the level block measured bands and none was Heavy or Severe.
      expect(AppTexts.waitsNoHeavyPeriods, 'No Heavy or Severe periods');
      // R5/R20: an answer of another day never stands under "today".
      expect(AppTexts.waitsTodayLabel(), 'Today, both sides');
      expect(
        AppTexts.waitsTodayLabel(day: 'Tue 8 Dec'),
        'Tue 8 Dec, both sides',
      );
      expect(AppTexts.waitsTodayLevelLabel(), 'Heavy/Severe today');
      expect(
        AppTexts.waitsTodayLevelLabel(day: 'Tue 8 Dec'),
        'Heavy/Severe, Tue 8 Dec',
      );
      expect(AppTexts.waitsNoneToday(), 'No waiting times recorded today.');
      expect(
        AppTexts.waitsNoneToday(day: 'Tue 8 Dec'),
        'No waiting times recorded on Tue 8 Dec.',
      );
      expect(
        AppTexts.waitsTodayShare(
          share: 0.25,
          levelBuckets: 160,
          windowBuckets: 169,
        ),
        'Heavy or Severe today: 25% of 160 measured 5-minute periods (of 169 '
        'so far)',
      );
      expect(
        AppTexts.waitsTodayShare(
          share: 0.25,
          levelBuckets: 280,
          windowBuckets: 288,
          day: 'Tue 8 Dec',
        ),
        'Heavy or Severe on Tue 8 Dec: 25% of 280 measured 5-minute periods '
        '(of 288)',
      );
      expect(
        AppTexts.waitsTodayShare(
          share: null,
          levelBuckets: 12,
          windowBuckets: 288,
          day: 'Tue 8 Dec',
        ),
        'Heavy or Severe on Tue 8 Dec: Not enough data (12 periods)',
      );
      expect(
        AppTexts.waitsOtherDay('Tue 8 Dec'),
        'These figures are for Tue 8 Dec, not for today.',
      );
      expect(
        AppTexts.waitsReceived(kJourneyNow, now: kJourneyNow),
        'Received 14:05',
      );
      expect(
        AppTexts.waitsReceived(kJourneyNow, now: DateTime.utc(2026, 12, 10, 1)),
        'Received Wed 9 Dec 14:05',
      );
    });

    test('the planner texts', () {
      final later = DateTime.utc(2026, 12, 10, 6, 5);
      expect(
        AppTexts.tripFor(kJourneyNow, now: kJourneyNow),
        'For 14:05 today',
      );
      expect(
        AppTexts.tripFor(later, now: kJourneyNow),
        'For Thu 10 Dec, 14:05',
      );
      expect(AppTexts.tripTime(kJourneyNow, now: kJourneyNow), '14:05');
      expect(AppTexts.tripTime(later, now: kJourneyNow), 'Thu 10 Dec, 14:05');
      expect(AppTexts.tripSubmit, 'Calculate Journey');
      expect(
        AppTexts.tripBestCaption(
          rankedBy: 'waiting_time',
          unavailableReason: null,
          planCheckpointCode: 'WOODLANDS',
        ),
        'Best time: shortest car wait at Woodlands',
      );
      expect(
        AppTexts.tripBestCaption(
          rankedBy: 'congestion_level',
          unavailableReason: null,
          planCheckpointCode: 'TUAS',
        ),
        'Best time: lowest congestion level at Tuas',
      );
      // Rule (lead decision Q3): no "Best time" from car minutes for a
      // motorcycle or a bus.
      expect(
        AppTexts.tripBestCaption(
          rankedBy: null,
          unavailableReason: 'ranked_by_car_wait',
          planCheckpointCode: 'WOODLANDS',
        ),
        'Best time is worked out for cars only.',
      );
      expect(
        AppTexts.tripBestCaption(
          rankedBy: null,
          unavailableReason: 'MADEUP_REASON',
          planCheckpointCode: 'WOODLANDS',
        ),
        isNull,
      );
    });

    test('the About sheet: the limit is the API\'s number or no number', () {
      expect(
        AppTexts.aboutReports(30),
        contains("Fewer than 30 is marked as 'few reports'."),
      );
      final unknown = AppTexts.aboutReports(null);
      expect(unknown, isNot(contains(RegExp(r'\d'))));
      expect(unknown, contains("marked as 'few reports'"));
    });

    test('no text of the simple screens says "journey time" as a figure', () {
      // Rule (contract 2.2.2): the drive is not estimated. The only place
      // the words stand is the sentence that says so.
      expect(AppTexts.totalTitle, isNot(contains('ourney')));
      expect(AppTexts.totalBothCheckpoints, isNot(contains('ourney')));
      expect(AppTexts.aboutTotal, contains('It is not the journey time.'));
    });
  });
}
