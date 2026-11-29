// The report models, the travel-mode label and the status sentences (Phase
// 10 contract 3.3, RP10-8, RP10-11; tests T10R-01 to T10R-03 and T10R-07).
//
// MADEUP_TEST_DB__observations_* are answers of the test-mode API recorded
// on 24 November 2026: their accounts and their waiting-time reports are
// MADE-UP test data, never a measured waiting time. Every body changed with
// editedSample is MADE-UP too.

import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/labels.dart';
import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/models/api_codes.dart';
import 'package:causeway_traffic/models/observation_models.dart';
import 'package:flutter_test/flutter_test.dart';

import '../helpers/samples.dart';

const String _guest = 'MADEUP_TEST_DB__observations_post_guest_201';
const String _registered = 'MADEUP_TEST_DB__observations_post_registered_201';
const String _again = 'MADEUP_TEST_DB__observations_post_again_200';
const String _flagged = 'MADEUP_TEST_DB__observations_post_flagged_201';

AppError _parseError(Map<String, dynamic> body) {
  try {
    parseAnswer(body, WaitReport.fromJson);
  } on AppError catch (error) {
    return error;
  }
  fail('the body was parsed, but it must be refused');
}

void main() {
  group('T10R-01 WaitReport.fromJson on the four 2xx samples', () {
    test('the registered 201 sample: every value kept as sent', () {
      // Rule (contract 3.3): the 11 keys of ObservationResponse, as sent.
      final report = WaitReport.fromJson(sampleBody(_registered));

      expect(report.id, 2);
      expect(report.checkpoint, 'WOODLANDS');
      expect(report.direction, 'SG_TO_MY');
      expect(report.travelMode, 'car');
      expect(report.observedAt, DateTime.utc(2026, 11, 24, 15, 50, 1));
      expect(report.observedAt.isUtc, isTrue);
      expect(report.clearedAt, isNull);
      // 12.5 stays 12.5: a double, never rounded to whole minutes.
      expect(report.waitMinutes, 12.5);
      expect(report.source, 'user_report');
      expect(report.qualityStatus, 'accepted');
      expect(report.reviewedAt, isNull);
      expect(report.createdAt, DateTime.utc(2026, 11, 24, 16, 20, 2, 250, 45));
      expect(report.createdAt.isUtc, isTrue);
    });

    test('the guest 201 sample is pending; 10.0 is read as a double', () {
      // Rule (contract 3.3): wait_minutes is read with readDouble.
      final report = WaitReport.fromJson(sampleBody(_guest));

      expect(report.id, 1);
      expect(report.waitMinutes, 10.0);
      expect(report.qualityStatus, 'pending');
      expect(report.observedAt, DateTime.utc(2026, 11, 24, 15, 40, 1));
      expect(report.clearedAt, isNull);
      expect(report.reviewedAt, isNull);
    });

    test('the 200 sample is the same stored row as the 201 sample', () {
      // Rule (contract RP10-12): a second send returns the stored row.
      final first = WaitReport.fromJson(sampleBody(_registered));
      final again = WaitReport.fromJson(sampleBody(_again));

      expect(again.id, first.id);
      expect(again.createdAt, first.createdAt);
      expect(again.waitMinutes, 12.5);
      expect(again.qualityStatus, 'accepted');
    });

    test('the flagged 201 sample', () {
      final report = WaitReport.fromJson(sampleBody(_flagged));

      expect(report.id, 3);
      expect(report.waitMinutes, 5.0);
      expect(report.qualityStatus, 'flagged');
      expect(report.observedAt, DateTime.utc(2026, 11, 24, 15, 55, 1));
    });

    test('a whole number of minutes (15, not 15.0) is accepted too', () {
      // MADE-UP: readDouble accepts any JSON number.
      final report = WaitReport.fromJson(
        editedSample(_registered, (b) => b['wait_minutes'] = 15),
      );
      expect(report.waitMinutes, 15.0);
    });

    test('a status the app does not know is kept as sent', () {
      // MADE-UP status value.
      final report = WaitReport.fromJson(
        editedSample(_registered, (b) => b['quality_status'] = 'madeup_new'),
      );
      expect(report.qualityStatus, 'madeup_new');
    });
  });

  group('T10R-02 a body the app cannot read is bad_response', () {
    test('a body without id', () {
      // Rule (contract 3.3): parseAnswer turns a parse failure into
      // AppError bad_response.
      final error = _parseError(
        editedSample(_registered, (b) => b.remove('id')),
      );

      expect(error.kind, AppErrorKind.badResponse);
      expect(error.code, 'bad_response');
    });

    test('wait_minutes sent as text', () {
      final error = _parseError(
        editedSample(_registered, (b) => b['wait_minutes'] = '12.5'),
      );

      expect(error.kind, AppErrorKind.badResponse);
      expect(error.code, 'bad_response');
    });

    test('id sent as 2.5 (not a JSON integer)', () {
      final error = _parseError(
        editedSample(_registered, (b) => b['id'] = 2.5),
      );
      expect(error.code, 'bad_response');
    });

    test('observed_at without a time zone', () {
      final error = _parseError(
        editedSample(
          _registered,
          (b) => b['observed_at'] = '2026-11-24T15:50:01',
        ),
      );
      expect(error.code, 'bad_response');
    });

    test('created_at null', () {
      final error = _parseError(
        editedSample(_registered, (b) => b['created_at'] = null),
      );
      expect(error.code, 'bad_response');
    });
  });

  group('T10R-03 WaitReportRequest.toJson', () {
    // MADE-UP request: 23:50 SGT on 21 Nov 2026 is 15:50 UTC.
    final request = WaitReportRequest(
      checkpoint: 'TUAS',
      direction: 'MY_TO_SG',
      travelMode: 'bus',
      joinedAt: DateTime.utc(2026, 11, 21, 15, 50),
      waitMinutes: 30,
    );

    test('exactly the five keys, with the values given', () {
      // Rule (contract RP10-4, RP10-8): five keys and nothing else.
      final json = request.toJson();

      expect(json.keys.toList(), [
        'checkpoint',
        'direction',
        'travel_mode',
        'observed_at',
        'wait_minutes',
      ]);
      expect(json['checkpoint'], 'TUAS');
      expect(json['direction'], 'MY_TO_SG');
      expect(json['travel_mode'], 'bus');
      expect(json['observed_at'], '2026-11-21T15:50:00.000Z');
      expect(json['wait_minutes'], 30);
    });

    test('cleared_at is never sent', () {
      // Rule (contract RP10-4): a report from the app has no clearance time.
      expect(request.toJson().containsKey('cleared_at'), isFalse);
    });

    test('wait_minutes is an int (a JSON integer)', () {
      // Rule (contract D10-11): the API refuses a double such as 0.3000...4.
      expect(request.toJson()['wait_minutes'], isA<int>());
    });

    test('observed_at ends with Z also for a time given in another zone', () {
      // Rule (contract D10-11): the API refuses a time without a zone. A
      // local (not UTC) DateTime is turned into UTC first.
      final local = WaitReportRequest(
        checkpoint: 'TUAS',
        direction: 'MY_TO_SG',
        travelMode: 'bus',
        joinedAt: DateTime.utc(2026, 11, 21, 15, 50).toLocal(),
        waitMinutes: 0,
      );
      final sent = local.toJson()['observed_at']! as String;

      expect(sent.endsWith('Z'), isTrue);
      expect(DateTime.parse(sent), DateTime.utc(2026, 11, 21, 15, 50));
      expect(local.toJson()['wait_minutes'], 0);
    });
  });

  group('cleared_at and reviewed_at WITH a value (review finding: every '
      'saved sample holds null for both)', () {
    test('both are read as UTC times', () {
      // MADE-UP: the registered sample as a row a person has checked. The
      // text form of reviewed_at is the one of the Phase 6 guide.
      final report = WaitReport.fromJson(
        editedSample(_again, (b) {
          b['reviewed_at'] = '2026-11-19T21:49:13.879549Z';
          b['cleared_at'] = '2026-11-24T16:02:31Z';
        }),
      );

      expect(
        report.reviewedAt,
        DateTime.utc(2026, 11, 19, 21, 49, 13, 879, 549),
      );
      expect(report.reviewedAt!.isUtc, isTrue);
      expect(report.clearedAt, DateTime.utc(2026, 11, 24, 16, 2, 31));
      expect(report.clearedAt!.isUtc, isTrue);
    });

    test('a time without a zone is refused, for each of the two keys', () {
      for (final key in ['reviewed_at', 'cleared_at']) {
        // Rule (contract 3.3): parse errors become bad_response.
        final error = _parseError(
          editedSample(_again, (b) => b[key] = '2026-11-19T21:49:13'),
        );

        expect(error.code, 'bad_response', reason: key);
      }
    });
  });

  group('T10R-07 labels and status sentences', () {
    test('travelModeLabel for every travel mode and an unknown one', () {
      // Rule (contract RP10-5): Car, Motorcycle, Bus, Other.
      expect(TravelModes.all, ['car', 'motorcycle', 'bus', 'other']);
      expect(travelModeLabel('car'), 'Car');
      expect(travelModeLabel('motorcycle'), 'Motorcycle');
      expect(travelModeLabel('bus'), 'Bus');
      expect(travelModeLabel('other'), 'Other');
      // An unknown value is shown as sent.
      expect(travelModeLabel('mixed'), 'mixed');
    });

    test('AppTexts.reportStatus for accepted, pending, flagged', () {
      // Rule (contract RP10-11): the three status sentences, word for word.
      expect(
        AppTexts.reportStatus('accepted'),
        'Status: stored and accepted by the automatic check.',
      );
      expect(
        AppTexts.reportStatus('pending'),
        'Status: stored, waiting for a check by a person (every report from '
        'a guest account is checked by a person).',
      );
      expect(
        AppTexts.reportStatus('flagged'),
        'Status: stored, marked for a check by a person.',
      );
    });

    test('any other status is shown as sent', () {
      // Rule (contract RP10-11): rejected is never returned by a send; if
      // it ever arrives it is shown as sent.
      expect(AppTexts.reportStatus('rejected'), 'Status: rejected');
      expect(AppTexts.reportStatus('madeup_new'), 'Status: madeup_new');
    });

    test('a report a PERSON has checked is never called "accepted by the '
        'automatic check" (review finding)', () {
      // MADE-UP time of a check.
      final reviewed = DateTime.utc(2026, 11, 24, 16, 25);
      // Rule (contract RP10-11): reviewed_at has a value -> a person.
      expect(
        AppTexts.reportStatus('accepted', reviewedAt: reviewed),
        'Status: stored and accepted after a check by a person.',
      );
      expect(
        AppTexts.reportStatus('flagged', reviewedAt: reviewed),
        'Status: flagged after a check by a person.',
      );
      // Without a check the sentences are the old ones.
      expect(
        AppTexts.reportStatus('accepted'),
        'Status: stored and accepted by the automatic check.',
      );
    });

    test('the database mode the app reacts to', () {
      expect(DatabaseModes.demo, 'demo');
    });

    test('the code lists of api_codes.dart', () {
      expect(ReportStatuses.pending, 'pending');
      expect(ReportStatuses.accepted, 'accepted');
      expect(ReportStatuses.flagged, 'flagged');
      expect(ReportStatuses.rejected, 'rejected');
      expect(Roles.user, 'user');
      expect(Roles.fieldSurveyor, 'field_surveyor');
      expect(Roles.admin, 'admin');
    });
  });
}
