// The models of the four /journey answers and the plan request
// (docs/ui_simplify_proposal.md, sections 3 and 5.3; tests FA-01, FA-02).
//
// MADEUP_SHAPE__journey_* were written by hand in the shape of the contract,
// before the /journey routes existed. Every value in them is MADE-UP: none
// is a measured level, a waiting time or any other project result.

import 'package:causeway_traffic/models/journey_analytics_models.dart';
import 'package:causeway_traffic/models/journey_models.dart';
import 'package:flutter_test/flutter_test.dart';

import '../contract/recording_map.dart';
import '../helpers/samples.dart';

typedef _Parser = Object Function(Map<String, dynamic> json);

/// Sample name -> its parser and the number of keys of its answer.
const Map<String, (_Parser, int)> _samples = {
  kJourneyEstimateReal: (JourneyEstimate.fromJson, 12),
  kJourneyEstimateDemo: (JourneyEstimate.fromJson, 12),
  kJourneyContextReal: (JourneyContext.fromJson, 8),
  kJourneyContextDemo: (JourneyContext.fromJson, 8),
  kJourneyPlanReal: (JourneyPlan.fromJson, 17),
  kJourneyPlanDemo: (JourneyPlan.fromJson, 17),
  kJourneyPlanMotorcycleDemo: (JourneyPlan.fromJson, 17),
  kJourneyPlanPattern: (JourneyPlan.fromJson, 17),
  kJourneyWaitsFallback: (JourneyAnalytics.fromJson, 23),
  kJourneyWaitsObserved: (JourneyAnalytics.fromJson, 23),
};

/// The keys of `body` that the parser did not read, as 'path.key'.
List<String> _unreadKeys(Map<String, dynamic> body, _Parser parse) {
  final all = <RecordingMap>[];
  parse(RecordingMap(body, 'body', all));
  return [
    for (final map in all)
      for (final key in map.keys)
        if (!map.read.contains(key)) '${map.path}.$key',
  ];
}

void main() {
  group('FA-01 the journey samples parse with their models', () {
    for (final entry in _samples.entries) {
      test('${entry.key}: every key is read (strict keys)', () {
        final (parse, keyCount) = entry.value;
        final body = sampleBody(entry.key);

        // Rule (contract section 3): the answer has exactly the keys of
        // its schema.
        expect(body.keys, hasLength(keyCount));
        // Rule (Phase 10 FC10-10): no key of the answer is left unread.
        expect(_unreadKeys(body, parse), isEmpty);
        // The request of the sample is the request of the route.
        final request = sampleFile(entry.key)['request'] as Map;
        expect('${request['path']}', startsWith('/api/v1/journey/'));
      });
    }

    test('the estimate without minutes (real data)', () {
      final estimate = journeyEstimateSample(kJourneyEstimateReal);

      expect(estimate.retrievedAt, kJourneyNow);
      expect(estimate.dataSource, 'real');
      expect(estimate.crossing, 'CAUSEWAY');
      expect(estimate.direction, 'SG_TO_MY');
      expect(estimate.travelMode, 'car');
      expect(estimate.modelledTravelMode, 'car');
      expect(estimate.notice, isNull);
      expect(estimate.legs.map((l) => l.checkpointCode), [
        'WOODLANDS',
        'JB_CIQ',
      ]);
      final woodlands = estimate.legs[0];
      expect(woodlands.position, 1);
      expect(woodlands.hasCameraCoverage, isTrue);
      expect(woodlands.isPairedEstimate, isFalse);
      expect(woodlands.sourceCheckpoint, isNull);
      expect(woodlands.measured.congestionLevel, 'HIGH');
      expect(
        woodlands.measured.observedAt,
        DateTime.utc(2026, 12, 9, 6, 2, 10),
      );
      expect(woodlands.forecastGeneratedAt, DateTime.utc(2026, 12, 9, 6, 3));
      expect(woodlands.horizons.map((h) => h.horizonMinutes), [0, 30, 60, 120]);
      expect(woodlands.horizons.map((h) => h.congestionLevel), [
        'HIGH',
        'HIGH',
        'MODERATE',
        'MODERATE',
      ]);
      // Rule (hard rule): a missing wait is null, never 0.
      for (final horizon in woodlands.horizons) {
        expect(horizon.predictedWaitMinutes, isNull);
        expect(horizon.waitLowerMinutes, isNull);
        expect(horizon.waitUpperMinutes, isNull);
        expect(horizon.waitUnavailableReason, 'not_enough_measured_data');
      }
      final jb = estimate.legs[1];
      expect(jb.hasCameraCoverage, isFalse);
      expect(jb.isPairedEstimate, isTrue);
      expect(jb.sourceCheckpoint, 'WOODLANDS');
      expect(jb.horizons.first.waitUnavailableReason, 'paired_estimate');
      expect(estimate.totals.map((t) => t.horizonMinutes), [0, 30, 60, 120]);
      for (final total in estimate.totals) {
        expect(total.totalWaitMinutes, isNull);
        expect(total.totalUnavailableReason, 'malaysian_side_no_estimate');
      }
    });

    test('the estimate with minutes (demonstration)', () {
      final estimate = journeyEstimateSample(kJourneyEstimateDemo);

      expect(estimate.dataSource, 'synthetic');
      expect(estimate.notice, 'Demonstration data - not real traffic');
      expect(estimate.servingModel?.trainingDataSource, 'synthetic');
      final woodlands = estimate.legs[0];
      expect(woodlands.horizons.map((h) => h.predictedWaitMinutes), [
        16.6,
        18.0,
        22.4,
        25.1,
      ]);
      expect(woodlands.horizons.first.waitLowerMinutes, 8.7);
      expect(woodlands.horizons.first.waitUpperMinutes, 24.5);
      expect(woodlands.horizons.first.confidenceLevel, 'UNAVAILABLE');
      // The Malaysian side has no minutes in any sample.
      for (final horizon in estimate.legs[1].horizons) {
        expect(horizon.predictedWaitMinutes, isNull);
      }
    });

    test('the context: weather and holidays', () {
      final real = journeyContextSample(kJourneyContextReal);
      expect(real.timezone, 'Asia/Singapore');
      expect(real.localDate, '2026-12-09');
      expect(real.weather.map((w) => w.areaCode), ['SG', 'JB']);
      expect(real.weather[0].status, 'ok');
      expect(real.weather[0].temperatureC, 31.0);
      expect(real.weather[0].condition, 'rain');
      expect(real.weather[0].validAt, DateTime.utc(2026, 12, 9, 5, 45));
      expect(real.holidays.map((h) => h.countryCode), ['SG', 'MY']);
      expect(real.holidays[0].isPublicHoliday, isFalse);
      expect(real.holidays[0].isSchoolHoliday, isTrue);

      final demo = journeyContextSample(kJourneyContextDemo);
      for (final weather in demo.weather) {
        // Rule: weather that is not available carries no value.
        expect(weather.status, 'unavailable');
        expect(weather.temperatureC, isNull);
        expect(weather.condition, isNull);
      }
    });

    test('the plans', () {
      final real = journeyPlanSample(kJourneyPlanReal);
      expect(real.planId, 41);
      expect(real.planStatus, 'ok');
      expect(real.rankedBy, 'congestion_level');
      expect(real.recommendedDepartureAt, DateTime.utc(2026, 12, 9, 8, 5));
      expect(real.planCheckpointCode, 'WOODLANDS');
      expect(real.departures, hasLength(4));
      expect(real.departures.map((d) => d.estimateBasis), [
        'forecast',
        'forecast',
        'forecast',
        'historical_pattern',
      ]);
      expect(real.departures.where((d) => d.isRecommended), hasLength(1));
      expect(real.departures.first.isRequestedTime, isTrue);
      expect(real.departures.last.legs.first.distinctDates, 8);
      expect(real.departures.last.legs.first.sampleCount, 96);

      final demo = journeyPlanSample(kJourneyPlanDemo);
      expect(demo.rankedBy, 'waiting_time');
      expect(demo.departures.map((d) => d.legs.first.predictedWaitMinutes), [
        22.4,
        16.6,
        25.1,
        19.5,
      ]);
      expect(demo.departures.last.legs.first.waitSampleCount, 14);

      final motorcycle = journeyPlanSample(kJourneyPlanMotorcycleDemo);
      expect(motorcycle.travelMode, 'motorcycle');
      expect(motorcycle.modelledTravelMode, 'car');
      expect(motorcycle.direction, 'MY_TO_SG');
      expect(motorcycle.recommendedDepartureAt, isNull);
      expect(motorcycle.rankedBy, isNull);
      expect(motorcycle.recommendationUnavailableReason, 'ranked_by_car_wait');
      for (final departure in motorcycle.departures) {
        expect(departure.legs.map((l) => l.checkpointCode), [
          'JB_CIQ',
          'WOODLANDS',
        ]);
        expect(departure.totalWaitMinutes, isNull);
        expect(departure.isRecommended, isFalse);
        for (final leg in departure.legs) {
          // Rule (hard rule): no car minutes for a motorcycle.
          expect(leg.predictedWaitMinutes, isNull);
        }
      }

      final pattern = journeyPlanSample(kJourneyPlanPattern);
      expect(pattern.departures.map((d) => d.estimateBasis).toSet(), {
        'historical_pattern',
      });
      expect(pattern.departures.map((d) => d.legs.first.waitSampleCount), [
        12,
        11,
        9,
        38,
      ]);
      expect(pattern.departures.last.legs.first.waitIsFallback, isTrue);
    });

    test('the analytics', () {
      final fallback = journeyAnalyticsSample(kJourneyWaitsFallback);
      expect(fallback.displayBasis, 'level_fallback');
      expect(fallback.dataSource, 'real');
      expect(fallback.minObservations, 30);
      expect(fallback.latestObservedAt, isNull);
      expect(fallback.today.observationCount, 0);
      // Rule (hard rule): no waiting time means null, never 0.
      expect(fallback.today.combinedMeanWaitMinutes, isNull);
      expect(fallback.week.combinedMeanWaitMinutes, isNull);
      expect(fallback.levelFallback.sourceCheckpoint, 'WOODLANDS');
      expect(fallback.levelFallback.today.highOrSevereShare, 0.25);
      expect(fallback.levelFallback.today.levelBuckets, 160);
      expect(fallback.levelFallback.today.windowBuckets, 169);
      expect(fallback.levelFallback.week.levelBuckets, 1500);
      expect(fallback.levelFallback.daily, hasLength(7));
      expect(fallback.levelFallback.daily[1].highOrSevereShare, isNull);
      expect(fallback.levelFallback.daily[1].levelBuckets, 12);
      expect(fallback.levelFallback.dayParts, hasLength(5));
      expect(fallback.levelFallback.busiestPeriod.bandCode, '16_21');
      expect(fallback.levelFallback.levelRule.rule, 'serving_forecaster');
      expect(
        fallback.levelFallback.latestBucketAt,
        DateTime.utc(2026, 12, 9, 6),
      );

      final observed = journeyAnalyticsSample(kJourneyWaitsObserved);
      expect(observed.displayBasis, 'observed_waits');
      expect(observed.dataSource, 'synthetic');
      expect(observed.observationSources, ['synthetic']);
      expect(observed.dailyStartDate, '2026-12-03');
      expect(observed.dailyEndDate, '2026-12-09');
      expect(observed.latestObservedAt, DateTime.utc(2026, 12, 9, 5, 40));
      expect(observed.today.combinedMeanWaitMinutes, 34.5);
      expect(observed.today.observationCount, 110);
      expect(observed.today.legs.map((l) => l.meanWaitMinutes), [21.0, 13.5]);
      expect(observed.week.combinedMeanWaitMinutes, 37.0);
      expect(observed.daily, hasLength(7));
      expect(observed.dayParts.map((g) => g.groupKey), [
        '00_05',
        '05_10',
        '10_16',
        '16_21',
        '21_24',
      ]);
      expect(observed.busiestPeriod.bandCode, '16_21');
      expect(observed.busiestPeriod.combinedMeanWaitMinutes, 44.0);
      expect(observed.checkpointComparison, hasLength(4));
    });

    test('a missing key is refused, an unknown extra key is ignored', () {
      // MADE-UP bodies: the sample without one key, and with one more.
      final without = editedSample(
        kJourneyEstimateReal,
        (b) => b.remove('totals'),
      );
      expect(() => JourneyEstimate.fromJson(without), throwsFormatException);
      final extra = editedSample(
        kJourneyEstimateReal,
        (b) => b['MADEUP_KEY'] = 1,
      );
      expect(JourneyEstimate.fromJson(extra).crossing, 'CAUSEWAY');
    });
  });

  group('FA-01 journeyVariant: the MADE-UP samples of the owner scenarios', () {
    test(
      'O1 Car, Singapore to Malaysia, Woodlands and BSI: the sample itself',
      () {
        final body = journeyVariant(kJourneyEstimateDemo);
        expect(body, sampleBody(kJourneyEstimateDemo));
      },
    );

    test('O2 Motorcycle, Malaysia to Singapore, Woodlands and BSI', () {
      final body = journeyVariant(
        kJourneyEstimateDemo,
        direction: 'MY_TO_SG',
        travelMode: 'motorcycle',
      );
      expect(_unreadKeys(body, JourneyEstimate.fromJson), isEmpty);
      final estimate = JourneyEstimate.fromJson(body);

      expect(estimate.travelMode, 'motorcycle');
      expect(estimate.direction, 'MY_TO_SG');
      expect(estimate.legs.map((l) => l.checkpointCode), [
        'JB_CIQ',
        'WOODLANDS',
      ]);
      expect(estimate.legs.map((l) => l.position), [1, 2]);
      for (final leg in estimate.legs) {
        for (final horizon in leg.horizons) {
          // Rule (hard rule): car values never appear for a motorcycle.
          expect(horizon.predictedWaitMinutes, isNull);
          expect(horizon.waitLowerMinutes, isNull);
          expect(horizon.waitUpperMinutes, isNull);
        }
      }
      expect(
        estimate.legs[1].horizons.first.waitUnavailableReason,
        'travel_mode_not_modelled',
      );
      for (final total in estimate.totals) {
        expect(total.totalWaitMinutes, isNull);
        expect(total.totalUnavailableReason, 'travel_mode_not_modelled');
      }
    });

    test('O3 Car, Singapore to Malaysia, Tuas and KSAB', () {
      final estimate = JourneyEstimate.fromJson(
        journeyVariant(kJourneyEstimateDemo, crossing: 'SECOND_LINK'),
      );

      expect(estimate.crossing, 'SECOND_LINK');
      expect(estimate.legs.map((l) => l.checkpointCode), [
        'TUAS',
        'SECOND_LINK',
      ]);
      expect(estimate.legs.map((l) => l.checkpointName), [
        'Tuas Checkpoint',
        'Kompleks Sultan Abu Bakar (Second Link CIQ)',
      ]);
      expect(estimate.legs[1].sourceCheckpoint, 'TUAS');
      expect(estimate.legs[0].horizons.first.predictedWaitMinutes, 16.6);
    });

    test('O4 Motorcycle, Malaysia to Singapore, Tuas and KSAB', () {
      final plan = JourneyPlan.fromJson(
        journeyVariant(
          kJourneyPlanDemo,
          crossing: 'SECOND_LINK',
          direction: 'MY_TO_SG',
          travelMode: 'motorcycle',
        ),
      );

      expect(plan.crossing, 'SECOND_LINK');
      expect(plan.direction, 'MY_TO_SG');
      expect(plan.travelMode, 'motorcycle');
      expect(plan.planCheckpointCode, 'TUAS');
      expect(plan.recommendedDepartureAt, isNull);
      expect(plan.rankedBy, isNull);
      expect(plan.recommendationUnavailableReason, 'ranked_by_car_wait');
      for (final departure in plan.departures) {
        expect(departure.legs.map((l) => l.checkpointCode), [
          'SECOND_LINK',
          'TUAS',
        ]);
        expect(departure.isRecommended, isFalse);
        expect(departure.totalWaitMinutes, isNull);
        for (final leg in departure.legs) {
          expect(leg.predictedWaitMinutes, isNull);
        }
      }

      final analytics = JourneyAnalytics.fromJson(
        journeyVariant(
          kJourneyWaitsObserved,
          crossing: 'SECOND_LINK',
          direction: 'MY_TO_SG',
          travelMode: 'motorcycle',
        ),
      );
      expect(analytics.travelMode, 'motorcycle');
      expect(analytics.legs.map((l) => l.checkpointCode), [
        'SECOND_LINK',
        'TUAS',
      ]);
      expect(analytics.today.legs.map((l) => l.checkpointCode), [
        'SECOND_LINK',
        'TUAS',
      ]);
      // The comparison keeps all four checkpoints.
      expect(analytics.checkpointComparison.map((c) => c.checkpointCode), [
        'WOODLANDS',
        'TUAS',
        'JB_CIQ',
        'SECOND_LINK',
      ]);
    });

    test('a motorcycle sample is never turned into a car sample', () {
      // Its minutes would have to be invented.
      expect(
        () => journeyVariant(kJourneyPlanMotorcycleDemo, travelMode: 'car'),
        throwsArgumentError,
      );
    });
  });

  group('FA-02 JourneyPlanRequest.toJson', () {
    test('four keys; the time as a UTC text', () {
      final request = JourneyPlanRequest(
        crossing: 'SECOND_LINK',
        direction: 'MY_TO_SG',
        travelMode: 'bus',
        departureTime: DateTime.utc(2026, 12, 9, 6, 5),
      );

      // Rule (contract 3.4): crossing, direction, travel_mode and
      // departure_time, nothing else.
      expect(request.toJson(), {
        'crossing': 'SECOND_LINK',
        'direction': 'MY_TO_SG',
        'travel_mode': 'bus',
        'departure_time': '2026-12-09T06:05:00.000Z',
      });
    });

    test('"Leave now": the key is sent with null', () {
      const request = JourneyPlanRequest(
        crossing: 'CAUSEWAY',
        direction: 'SG_TO_MY',
        travelMode: 'car',
        departureTime: null,
      );

      final json = request.toJson();
      expect(json.keys, [
        'crossing',
        'direction',
        'travel_mode',
        'departure_time',
      ]);
      expect(json['departure_time'], isNull);
    });
  });
}
