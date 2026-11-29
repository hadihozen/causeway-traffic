import 'package:causeway_traffic/models/traffic_models.dart';
import 'package:causeway_traffic/core/labels.dart';
import 'package:causeway_traffic/core/number_format.dart';
import 'package:causeway_traffic/core/time_format.dart';

/// The honesty texts of the app (contract TF9-8, hard rule 6). Every screen
/// that shows one of these uses this member, so the words are the same
/// everywhere.
abstract final class AppTexts {
  // Demonstration, paired, provisional, pattern
  static const String demoNotice = 'Demonstration data - not real traffic';
  static String pairedEstimate(String source) =>
      'Paired estimate copied from $source (Singapore side); no camera at this checkpoint';
  static const String pairedEstimateNoSource =
      'Paired estimate copied from the Singapore side; no camera at this checkpoint';
  static const String provisionalLevel =
      'Provisional level (from provisional detector thresholds)';
  static const String patternBased =
      "Pattern-based estimate: it does not react to today's traffic";

  // Levels and confidence
  static String levelChip(String? level) => 'Congestion: ${levelLabel(level)}';
  static String noLevel(String? reason) =>
      'No level: ${levelUnavailableText(reason)}';
  static String confidence(String level) =>
      'Confidence: ${confidenceLabel(level)}';
  static const String countsConfidence =
      'Confidence: not rated for camera counts.';
  static String detectorLine(String? status, String? accuracy) => status == null
      ? 'Detector: not named in this answer.'
      : 'Detector: $status; accuracy: ${accuracy ?? 'not given'}.';
  static const String analyticsConfidence =
      'Confidence: not rated. Analytics are counts of camera rows; each figure says how '
      'many rows and 5-minute periods it rests on.';

  // Waiting time, saving, journey
  static const String waitNotEnoughData = 'not enough measured data yet';

  /// WT9-1. A null wait is never 0, never '-' and never empty.
  static String wait({
    required double? minutes,
    double? lower,
    double? upper,
    String? unavailableReason,
  }) {
    if (minutes != null) {
      final range = (lower != null && upper != null)
          ? ' (range ${lower.toStringAsFixed(1)} to ${upper.toStringAsFixed(1)} min)'
          : '';
      return 'Waiting time: ${formatMinutes(minutes)}$range';
    }
    switch (unavailableReason) {
      case null:
      case 'not_enough_measured_data':
        return 'Waiting time: $waitNotEnoughData';
      case 'paired_estimate':
        return 'Waiting time: $waitNotEnoughData (none is given for a paired estimate)';
      case 'no_usable_forecast':
        return 'Waiting time: $waitNotEnoughData (no usable forecast)';
      default:
        return 'Waiting time: $waitNotEnoughData ($unavailableReason)';
    }
  }

  static const String waitScope =
      'Car waiting time at this checkpoint only; total journey time is not estimated.';

  /// WT9-2. Returns null when both values are null (the no_estimate status
  /// says why; nothing is shown).
  static String? saving({required double? minutes, String? unavailableReason}) {
    if (minutes != null) {
      return 'Saves about ${formatMinutes(minutes)} of checkpoint waiting time';
    }
    switch (unavailableReason) {
      case null:
        return null;
      case 'paired_estimate':
        return 'Time saving: not given, because a paired estimate has no waiting time.';
      case 'no_other_option':
        return 'Time saving: not given, because there was no other option to compare.';
      case 'not_enough_measured_data':
        return 'Time saving: not given, because there is not enough measured data yet.';
      default:
        return 'Time saving: not given ($unavailableReason).';
    }
  }

  // Score and counts
  static String score(double score) =>
      'Congestion score: ${formatOneDecimal(score)} of 100 (a proxy from camera counts, '
      'never a waiting time)';
  static String vehicles(int total, {required bool lowerBound}) =>
      lowerBound ? 'Vehicles: at least $total' : 'Vehicles: $total';
  static String vehiclesByType(VehicleCounts c) =>
      'Cars ${c.car}, motorcycles ${c.motorcycle}, buses ${c.bus}, '
      'heavy vehicles ${c.heavyVehicle}';
  static const String lowerBoundNote =
      'A camera region was full, so these counts are a lower bound (at least this many).';
  static String regionsReporting(int reporting, int confirmed) =>
      'Camera regions reporting: $reporting of $confirmed';

  // Time and old data
  static String timestamp(String label, DateTime time, {bool isOld = false}) =>
      '$label: ${formatSg(time)}${isOld ? ' (old data)' : ''}';
  static String oldData(String subject, DateTime receivedAt) =>
      'Old data: $subject. The latest request failed, so this is the last answer '
      'received, at ${formatSg(receivedAt)}. It is not current.';
  static String updatingOld(String subject, DateTime receivedAt) =>
      'Updating: $subject. The answer shown was received at '
      '${formatSg(receivedAt)}, so it may not be current.';
  static String oldPlan(DateTime receivedAt) =>
      'This answer was received at ${formatSg(receivedAt)} and may no longer '
      'be current. Tap Get recommendation for a new one.';

  // Forecast states
  static const String noForecastYet =
      'No forecast yet. This is normal until a forecasting model is switched on.';
  static String staleForecast(DateTime? generatedAt) => generatedAt == null
      ? 'Forecast out of date. It is not shown as current.'
      : 'Forecast out of date (made ${formatSg(generatedAt)}). It is not shown as current.';
  static String forecastStatus(String status) => 'Forecast status: $status';

  // Planner
  static const String noEstimateTitle = 'No estimate available';
  static const String noEstimateNormal =
      'This is a normal answer: there is no usable forecast or pattern for this request '
      'yet, so nothing was stored.';
  static const String explanationTimesNote =
      'Times in this explanation are Singapore time (SGT).';

  // Attributions and notices
  static const String attributionLtaShort =
      'Traffic images: LTA DataMall / data.gov.sg (Singapore Open Data Licence version 1.0)';
  static const String attributionLtaFull =
      'Contains information from the Traffic Images dataset accessed in 2026 from LTA '
      'DataMall and data.gov.sg, which is made available under the terms of the Singapore '
      'Open Data Licence version 1.0.';
  static const String ltaLicenceName =
      'Singapore Open Data Licence version 1.0';
  static const String ltaLicenceUrl =
      'https://datamall.lta.gov.sg/content/datamall/en/SingaporeOpenDataLicence.html';
  static const String notEndorsed =
      'This app is not affiliated with or endorsed by the Land Transport Authority or any '
      'other authority.';
  static const String attributionOpenMeteo =
      'Weather data by Open-Meteo.com (CC BY 4.0)';
  static const String openMeteoUrl = 'https://open-meteo.com/';
  static const String attributionOsm =
      'Map data: OpenStreetMap contributors (ODbL)';
  static const String attributionHolidays =
      'Public holidays: Nager.Date and the holidays library (MIT licence)';
  static const String disclaimer =
      'Every figure in this app is an estimate. Camera counts can be too low at night, in '
      'rain or when vehicles hide each other. A waiting time is the car waiting time at one '
      'checkpoint; the app never estimates total journey time.';
  static const String timeZoneNote =
      'All times are Singapore time (SGT, UTC+8), which is also the time in Johor.';
  static const String mapPositionsNote =
      'Checkpoint positions come from OpenStreetMap contributors. The Malaysian positions '
      'are map-pin values (about 11 m), not survey values.';

  // Guest account
  static const String guestLimits =
      'A guest account lives only on this phone. It is lost for good if you log out, clear '
      "the app's data, uninstall the app or do not open the app for 60 days. Create an "
      'account to keep it.';
  static const String guestLogoutTitle = 'Log out of the guest account?';
  static const String guestLogoutBody =
      'You are using a guest account. If you log out, this guest account and everything in '
      'it (preferences, alert settings and stored plans) are lost for good. To keep them, '
      'create an account first.';
  static const String guestLogoutConfirm = 'Log out and lose the guest account';
  static const String logoutTitle = 'Log out?';
  static const String logoutBody =
      'You can sign in again with your e-mail and password.';
  static const String logoutConfirm = 'Log out';
  static const String cancel = 'Cancel';
  static const String guestLostMessage =
      'Your guest session ended and that guest account cannot be reached again. Continue '
      'as a new guest or sign in.';
  static const String sessionEndedMessage =
      'Your session has ended. Please sign in again.';
  static const String loggedOutMessage = 'You have logged out.';

  // Waiting-time report (Phase 10 contract 3.2). Starting wording: it needs
  // the owner's and the supervisor's agreement before reports are opened on
  // real data.
  static const String reportCollected =
      'What you enter and what is sent: the checkpoint, the direction, how you travelled, '
      'the time you joined the queue and the minutes you waited. The app adds nothing from '
      'the phone: no position, no photo and no free text. Send only a waiting time you '
      'measured yourself.';
  static const String reportMeaning =
      'A waiting time is measured at one checkpoint: from the moment you joined the back of '
      'the queue until you passed its last control point. A full crossing passes two '
      'checkpoints; send one report for each one you measured.';
  static const String reportUse =
      'The report is stored on the project server with your account and the time it '
      'arrived. The student who runs this project may check it, and a report from a guest '
      'account always waits for that check. Accepted reports are used to train and to check '
      'waiting-time estimates. The status shown after sending can change after a check; '
      'this app cannot show a later change. A sent report cannot be changed or deleted in '
      'the app, and it stays on the server if you log out.';
  static const String reportMayBeClosed =
      'The server may be closed for reports. The app learns that only when you tap Send '
      'report; then nothing is stored.';
  static const String reportSafety =
      'Do not use the phone while driving. Send the report after the crossing, or let a '
      'passenger do it.';
  static const String reportOwnFigure =
      'This is the waiting time you reported yourself. It is not an estimate of the app, so '
      'it has no confidence rating.';
  static const String reportStoredTitle = 'Report stored.';
  static const String reportAlreadyStoredTitle =
      'This report was already stored. Nothing new was saved.';

  /// RP10-12 (added after review). The API answers 200 when a report for
  /// the same account, checkpoint, direction and join time is stored
  /// already; the travel mode and the minutes are not part of that rule.
  /// So the stored values can differ from what was typed now, and the app
  /// says so instead of showing them as "what you reported" without a word.
  static const String reportStoredValuesDiffer =
      'An earlier report for this checkpoint, direction and join time is stored. The '
      'values below are the stored ones; what you entered now was not saved.';

  /// RP10-11. A status the app does not know is shown as sent.
  ///
  /// `reviewedAt` is the API's reviewed_at: it has a value once a PERSON
  /// has checked the report. Then the status was not given by the automatic
  /// check, and the sentence must not say so.
  static String reportStatus(String status, {DateTime? reviewedAt}) {
    if (reviewedAt != null) {
      return status == 'accepted'
          ? 'Status: stored and accepted after a check by a person.'
          : 'Status: $status after a check by a person.';
    }
    switch (status) {
      case 'accepted':
        return 'Status: stored and accepted by the automatic check.';
      case 'pending':
        return 'Status: stored, waiting for a check by a person (every report from a '
            'guest account is checked by a person).';
      case 'flagged':
        return 'Status: stored, marked for a check by a person.';
      default:
        return 'Status: $status';
    }
  }

  // Refusals of a report (RP10-13). Each says that nothing was stored.
  static const String reportEntryClosed =
      'The server is not accepting waiting-time reports at the moment. Nothing was stored.';
  static const String reportDemoServer =
      'This is the demonstration server. It does not store waiting-time reports. Nothing '
      'was stored.';
  static const String reportDemoNotice =
      'Reports cannot be sent to the demonstration server.';
  static const String reportDailyLimit =
      'This account has reached the daily limit of waiting-time reports. Nothing was '
      'stored. Try again tomorrow (Singapore time).';
  static const String reportServerInFuture =
      'The server did not accept the times: the join time or the end of the wait is later '
      "than the server's clock. Nothing was stored.";
  // No number of hours here: the limit is a setting of the server
  // (OBS_USER_REPORT_MAX_AGE_HOURS), which the app cannot read.
  static const String reportServerTooOld =
      'The server did not accept the join time: it is too long ago. Nothing was stored.';

  /// RP10-14: no answer, or a server fault. The app does not know whether
  /// the report was stored, and says so.
  static String reportOutcomeUnknown(String message) =>
      '$message The app cannot tell whether the server stored the report. It is not kept '
      'on this phone and it is not sent again by itself. Your entries are still in the '
      'form; sending the same entries again does not store a second copy.';
  static const String reportSurveyorNotice =
      'This account is a field surveyor account. Field timings are entered with the '
      'paper-sheet helper on the PC, not in the app.';

  // The checks of the form before anything is sent (RP10-7), in order.
  static const String reportNeedCheckpoint = 'Choose the checkpoint.';
  static const String reportNeedDirection = 'Choose the direction.';
  static const String reportNeedMode = 'Choose how you travelled.';
  static const String reportNeedJoinTime =
      'Pick the time you joined the queue.';
  static const String reportNeedMinutes =
      'Enter the minutes you waited as a whole number from 0 to 600.';
  static const String reportJoinInFuture =
      'The time you joined the queue cannot be in the future.';
  static const String reportJoinTooOld =
      'The time you joined the queue must be within the last 24 hours.';
  static const String reportWaitNotEnded =
      'This wait has not ended yet: the join time plus the minutes waited is later than '
      'now. Send the report after you are through.';

  // Local alerts
  static const String alertLimits =
      'How alerts work: the app checks for alerts only while it is open on the Home '
      'screen, each time Home refreshes its data (about once a minute). It cannot alert you '
      'while it is closed or while another screen is open, and the server sends no push '
      'messages. Android may delay or group notifications. Alerts follow your travel '
      'preferences: your preferred checkpoint and usual direction, or every checkpoint and '
      'both directions if you have not chosen them.';
  static const String permissionBlocked =
      'Notifications are blocked for this app, so alerts cannot be shown. You can allow '
      "them in the phone's settings for this app.";
  static const String notAvailableAlert =
      'Saved for later. The app cannot raise this alert yet: the server gives no weather '
      'or holiday forecast.';
}
