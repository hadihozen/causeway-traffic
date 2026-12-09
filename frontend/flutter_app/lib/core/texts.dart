import 'package:causeway_traffic/core/journey.dart';
import 'package:causeway_traffic/models/api_codes.dart';
import 'package:causeway_traffic/models/traffic_models.dart';
import 'package:causeway_traffic/core/labels.dart';
import 'package:causeway_traffic/core/number_format.dart';
import 'package:causeway_traffic/core/time_format.dart';
import 'package:intl/intl.dart';

// Formats of the journey screens. Every time is the Singapore wall clock.
final DateFormat _clockOnly = DateFormat('HH:mm', 'en_US');
final DateFormat _dayOnly = DateFormat('EEE d MMM', 'en_US');
final DateFormat _dateClock = DateFormat('d MMM, HH:mm', 'en_US');
final NumberFormat _wholeNumber = NumberFormat('#,##0', 'en_US');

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

  // -------------------------------------------------------------------
  // The simple screens around "estimated waiting time"
  // (docs/ui_simplify_proposal.md, section 2). Naming: one prefix per
  // place, the same word as the widget keys of that place.
  //   nav*      bottom bar and page titles
  //   journey*  the journey selection panel (keys journey.*)
  //   home*     Home (keys home.*)
  //   card*     the checkpoint waiting card (keys <prefix>.leg.<CODE>.*)
  //   total*    the total card (keys <prefix>.total.*)
  //   chart*    the forecast chart of Home (keys home.chart.*)
  //   context*  the weather and holiday line (key home.context)
  //   waits*    Analytics (keys waits.*)
  //   trip*     Planner (keys trip.*)
  //   about*    the "About these figures" sheet (key about.sheet)
  // Rules every text here keeps: a missing value is words, never 0 and
  // never a dash; a level is never turned into minutes; "Measured" is used
  // only for a level the cameras gave at a checkpoint with cameras.
  // -------------------------------------------------------------------

  // Times and counts of the journey screens (formatting only).
  /// '14:05' (Singapore time, no zone letters: the About sheet and the
  /// existing pages say that times are Singapore time).
  static String sgClock(DateTime instant) =>
      _clockOnly.format(toSgWallClock(instant));

  /// 'Tue 8 Dec'.
  static String sgDay(DateTime instant) =>
      _dayOnly.format(toSgWallClock(instant));

  /// 'Mon 7 Dec 13:10': the day is always given.
  static String sgDayClock(DateTime instant) =>
      '${sgDay(instant)} ${sgClock(instant)}';

  /// '8 Dec, 13:40'.
  static String sgDateClock(DateTime instant) =>
      _dateClock.format(toSgWallClock(instant));

  /// The day of an API date: '2026-12-08' -> 'Tue 8 Dec'. A text that is
  /// not a valid YYYY-MM-DD date is returned unchanged.
  static String apiDay(String ymd) {
    final parts = ymd.split('-');
    if (parts.length != 3) {
      return ymd;
    }
    final year = int.tryParse(parts[0]);
    final month = int.tryParse(parts[1]);
    final day = int.tryParse(parts[2]);
    if (year == null || month == null || day == null) {
      return ymd;
    }
    final date = DateTime.utc(year, month, day);
    if (date.year != year || date.month != month || date.day != day) {
      return ymd;
    }
    return _dayOnly.format(date);
  }

  /// True when two instants fall on the same Singapore date.
  static bool sameSgDay(DateTime a, DateTime b) {
    final x = toSgWallClock(a);
    final y = toSgWallClock(b);
    return x.year == y.year && x.month == y.month && x.day == y.day;
  }

  /// 1500 -> '1,500'.
  static String count(int value) => _wholeNumber.format(value);

  /// A temperature as the API gave it: 31.0 -> '31 °C', 30.6 -> '30.6 °C'.
  static String temperature(double celsius) =>
      celsius == celsius.roundToDouble()
      ? '${celsius.round()} °C'
      : '${celsius.toStringAsFixed(1)} °C';

  // Words shared by the simple screens
  static const String notAvailable = 'Not available';
  static const String notEnoughData = 'Not enough data';
  static const String aboutFigures = 'About these figures';
  static const String tryAgain = 'Try again';

  /// '14:05'; with [now] given, a time that is not on today's Singapore
  /// date carries its day ('6 Dec, 09:12'), so an old time never reads as
  /// one of today.
  static String sgClockOrDate(DateTime instant, {DateTime? now}) =>
      now == null || sameSgDay(instant, now)
      ? sgClock(instant)
      : sgDateClock(instant);

  /// 'Received 14:05' ('Received 8 Dec, 23:00' on another day, with [now]).
  static String received(DateTime receivedAt, {DateTime? now}) =>
      'Received ${sgClockOrDate(receivedAt, now: now)}';

  /// 'Forecast made 14:03' ('Forecast made 6 Dec, 09:12' on another day,
  /// with [now]).
  static String forecastMade(DateTime generatedAt, {DateTime? now}) =>
      'Forecast made ${sgClockOrDate(generatedAt, now: now)}';

  /// 'Received 8 Dec, 23:00': always with its day. For a page without a
  /// running clock (the Planner), where an answer can stay on screen into
  /// another day.
  static String receivedDated(DateTime receivedAt) =>
      'Received ${sgDateClock(receivedAt)}';

  // Bottom bar and page titles (2.0, 2.5, 2.6)
  static const String navHome = 'Home';
  static const String navAnalytics = 'Analytics';
  static const String navPlanner = 'Planner';
  static const String navProfile = 'Profile';
  static const String overviewTitle = 'All checkpoints';
  static const String advancedAnalyticsTitle = 'Advanced analytics';
  static const String advancedAnalyticsSubtitle =
      'Detailed camera statistics, including the congestion score';

  // Journey selection panel (2.1)
  static const String journeyVehicle = 'Vehicle';
  static const String journeyDirection = 'Direction';
  static const String journeySgSide = 'Singapore side';
  static const String journeyMySide = 'Malaysian side';
  static const String journeyChange = 'Change';
  static const String journeyApply = 'Apply';

  /// The folded panel: 'Car, Singapore to Malaysia, Woodlands and BSI'. The
  /// two checkpoints stand in travel order.
  static String journeySummary({
    required String travelMode,
    required String direction,
    required String crossing,
  }) {
    final codes = checkpointsInTravelOrder(crossing, direction);
    return '${travelModeLabel(travelMode)}, ${directionLabel(direction)}, '
        '${checkpointShortLabel(codes[0])} and '
        '${checkpointShortLabel(codes[1])}';
  }

  // Home (2.2)
  /// The second line of the Home title bar: 'Wed 9 Dec, 14:05'.
  static String homeClock(DateTime now) => '${sgDay(now)}, ${sgClock(now)}';
  static const String homeHeading = 'Where are you heading?';
  static const String homeSubheading =
      'Check estimated checkpoint waiting times.';
  static const String homeCheck = 'Check Waiting Time';
  static const String homeOpenMap = 'Live cameras';
  static const String homeOpenPredictions = 'Forecast details';
  static const String homeOpenOverview = 'All checkpoints';
  static const String homeContextError = 'Weather and holidays: not available';

  /// Shown in place of the cards, the total and the chart while the
  /// dropdowns differ from the journey that was last checked.
  static const String homePendingSelection =
      'Press Check Waiting Time to see this journey.';

  /// The subjects of the old-data and updating banners.
  static const String homeEstimateSubject = 'the waiting-time estimates';
  static const String homeContextSubject = 'weather and holidays';

  // Checkpoint waiting card (2.2.1)
  static const String cardNoData = 'No data';
  static const String cardNoEstimate = 'No estimate';
  static const String cardMeasured = 'Measured';
  static const String cardEstimate = 'Estimate';
  static const String cardForecast = 'Forecast';
  static const String cardUsualPattern = 'Usual pattern';
  static const String cardForecastEstimate = 'Forecast, estimate';
  static const String cardUsualPatternEstimate = 'Usual pattern, estimate';

  /// The badge of a planner leg: its basis, and "estimate" on the leg
  /// without cameras. Never "Measured".
  static String cardBasisBadge(String estimateBasis, {required bool paired}) {
    final pattern = estimateBasis == EstimateBases.historicalPattern;
    if (paired) {
      return pattern ? cardUsualPatternEstimate : cardForecastEstimate;
    }
    return pattern ? cardUsualPattern : cardForecast;
  }

  /// 'Model estimate, confidence: Unavailable'.
  static String cardModelEstimate(String confidenceLevel) =>
      'Model estimate, confidence: ${confidenceLabel(confidenceLevel)}';
  static const String cardWaitNoEstimate = 'Wait: no estimate yet';
  static const String cardNoEstimateYet = 'No estimate yet';
  static const String cardWaitCarsOnly = 'Wait: estimated for cars only';

  /// 'No estimate yet. Copied from Woodlands'.
  static String cardCopiedFrom(String sourceShortName) =>
      '$cardNoEstimateYet. Copied from $sourceShortName';

  /// A planner option that cannot be used: 'No estimate: the newest
  /// forecast is too old'.
  static String cardUnusable(String reason) =>
      '$cardNoEstimate: ${planReasonText(reason)}';

  /// 'Typical past wait, 12 reports', plus ' (all days at this hour)' for a
  /// fallback cell. Generated demonstration values are never called
  /// reports.
  static String cardTypicalWait(
    int reports, {
    required bool isFallback,
    bool synthetic = false,
  }) =>
      'Typical past wait, ${waitsCount(reports, synthetic: synthetic)}'
      '${isFallback ? ' (all days at this hour)' : ''}';

  /// The same line when the answer gives no number of reports.
  static const String cardTypicalWaitNoCount = 'Typical past wait';

  /// 'Level measured 14:02': the time stands with the level, not with the
  /// minutes.
  ///
  /// Every time line of the card takes [now]: a time that is not on
  /// today's Singapore date then carries its day ('Level measured 8 Dec,
  /// 23:58').
  static String cardLevelMeasured(DateTime observedAt, {DateTime? now}) =>
      'Level measured ${sgClockOrDate(observedAt, now: now)}';

  /// 'From Woodlands 14:02' (a checkpoint without cameras). Only for a
  /// level the cameras of the source measured, never for a model level.
  static String cardFromSource(
    String sourceShortName,
    DateTime observedAt, {
    DateTime? now,
  }) => 'From $sourceShortName ${sgClockOrDate(observedAt, now: now)}';

  /// The same line when the answer names no source checkpoint.
  static String cardFromSingaporeSide(DateTime observedAt, {DateTime? now}) =>
      'From the Singapore side ${sgClockOrDate(observedAt, now: now)}';

  /// Camera rows exist but give no level.
  static String cardCameraDataAt(DateTime observedAt, {DateTime? now}) =>
      'Camera data from ${sgClockOrDate(observedAt, now: now)}';

  /// 'Woodlands camera data from 14:02': a checkpoint without cameras
  /// whose source has camera rows but no level, and no forecast level
  /// either. With a null source 'Singapore-side camera data from 14:02'.
  static String cardSourceCameraDataAt(
    String? sourceShortName,
    DateTime observedAt, {
    DateTime? now,
  }) =>
      '${sourceShortName ?? 'Singapore-side'} camera data from '
      '${sgClockOrDate(observedAt, now: now)}';
  static const String cardNoRecentCamera = 'No recent camera data';

  /// 'From 8 past days'.
  static String cardFromPastDays(int days) =>
      days == 1 ? 'From 1 past day' : 'From ${count(days)} past days';

  // Total card (2.2.2). Never "journey time": the drive is not estimated.
  static const String totalTitle = 'Total Estimated Waiting Time';
  static const String totalBothCheckpoints = 'Both checkpoints, model estimate';

  /// The reason line of a total that is not available.
  static String totalReason(String? reason) {
    switch (reason) {
      case null:
        return 'No total is given.';
      case JourneyTotalReasons.legUnavailable:
        return 'A checkpoint has no current forecast.';
      case JourneyTotalReasons.travelModeNotModelled:
        return 'Waiting times are estimated for cars only.';
      case JourneyTotalReasons.malaysianSideNoEstimate:
        return 'No waiting-time estimate for the Malaysian side yet.';
      case JourneyTotalReasons.notEnoughMeasuredData:
        return 'Not enough measured waiting times yet.';
      default:
        return 'No total is given ($reason).';
    }
  }

  // Forecast chart of Home (2.2.3)
  static const String chartTitleMinutes = 'Waiting Time Forecast';
  static const String chartTitleLevels = 'Congestion Forecast';
  static const String chartNoWaitEstimate = 'No waiting-time estimate yet';

  /// The line under the level chart for a vehicle other than the car.
  static const String chartCarsOnly =
      'Waiting times are estimated for cars only.';
  static const String chartMinutesNote = 'Minutes are model estimates.';
  static const String chartNoForecast = 'No forecast yet.';
  static const String chartForecastStale = 'The forecast is out of date.';
  static const String chartLegendMeasured = cardMeasured;
  static const String chartLegendForecast = cardForecast;

  /// The label of a point on the time axis: 'Now', '+30', '+60', '+120'.
  static String chartAxis(int horizonMinutes) =>
      horizonMinutes == 0 ? 'Now' : '+$horizonMinutes';

  /// 'BSI: no estimate' (a leg without any minutes, minutes mode).
  static String chartLegendNoEstimate(String shortName) =>
      '$shortName: no estimate';

  /// 'BSI (estimate, copied from Woodlands)'.
  static String chartLegendCopied(String shortName, String sourceShortName) =>
      '$shortName (estimate, copied from $sourceShortName)';

  /// 'BSI (estimate)': the same entry when the answer names no source
  /// checkpoint.
  static String chartLegendEstimate(String shortName) =>
      '$shortName (estimate)';

  /// The point of a tooltip: 'now' or '+30 (14:35)'.
  static String chartPoint(int horizonMinutes, DateTime targetTime) =>
      horizonMinutes == 0 ? 'now' : '+$horizonMinutes (${sgClock(targetTime)})';

  /// 'Woodlands, measured 14:02: Heavy' (camera checkpoint, measured level).
  static String chartTipMeasured(
    String shortName,
    DateTime observedAt,
    String level, {
    DateTime? now,
  }) =>
      '$shortName, measured ${sgClockOrDate(observedAt, now: now)}: '
      '${levelLabel(level)}';

  /// 'Woodlands, measured: Heavy': the same line when the answer gives no
  /// time for the measured level.
  static String chartTipMeasuredNoTime(String shortName, String level) =>
      '$shortName, measured: ${levelLabel(level)}';

  /// 'Woodlands, now: Heavy (model)' and 'Woodlands, +30 (14:35): Heavy
  /// (forecast)': a level of the model at a camera checkpoint.
  static String chartTipLevel(
    String shortName,
    int horizonMinutes,
    DateTime targetTime,
    String? level,
  ) =>
      '$shortName, ${chartPoint(horizonMinutes, targetTime)}: '
      '${levelLabel(level)} (${horizonMinutes == 0 ? 'model' : 'forecast'})';

  /// 'BSI, +30 (14:35): Heavy (estimate, copied from Woodlands)'.
  static String chartTipCopied(
    String shortName,
    int horizonMinutes,
    DateTime targetTime,
    String? level,
    String sourceShortName,
  ) =>
      '$shortName, ${chartPoint(horizonMinutes, targetTime)}: '
      '${levelLabel(level)} (estimate, copied from $sourceShortName)';

  /// 'BSI, +30 (14:35): Heavy (estimate)': the same line when the answer
  /// names no source checkpoint.
  static String chartTipEstimate(
    String shortName,
    int horizonMinutes,
    DateTime targetTime,
    String? level,
  ) =>
      '$shortName, ${chartPoint(horizonMinutes, targetTime)}: '
      '${levelLabel(level)} (estimate)';

  /// 'Woodlands, +60 (15:05): 18.0 min (model estimate, range 9.5 to
  /// 26.5), Moderate'; with null minutes 'Woodlands, +60 (15:05): no
  /// estimate, Moderate'.
  static String chartTipMinutes(
    String shortName,
    int horizonMinutes,
    DateTime targetTime, {
    required double? minutes,
    required double? lower,
    required double? upper,
    required String? level,
  }) {
    final point = '$shortName, ${chartPoint(horizonMinutes, targetTime)}';
    if (minutes == null) {
      return '$point: no estimate, ${levelLabel(level)}';
    }
    final range = (lower != null && upper != null)
        ? ', range ${formatOneDecimal(lower)} to ${formatOneDecimal(upper)}'
        : '';
    return '$point: ${formatMinutes(minutes)} (model estimate$range), '
        '${levelLabel(level)}';
  }

  // Weather and holiday line (2.2.4). Facts of the day only: no sentence
  // about any effect on traffic.
  /// 'Singapore 31 °C, rain (15:45)'. The valid time is always given; with
  /// [now], a time on another Singapore date carries its day ('(8 Dec,
  /// 23:45)').
  static String contextWeatherOk({
    required String areaCode,
    required double? temperatureC,
    required String? condition,
    required DateTime? validAt,
    DateTime? now,
  }) =>
      '${_weatherValues(areaCode, temperatureC, condition)} '
      '(${validAt == null ? 'time not given' : sgClockOrDate(validAt, now: now)})';

  /// 'Singapore 31 °C, rain (old: Mon 7 Dec 13:10)'. The day is always
  /// given.
  static String contextWeatherStale({
    required String areaCode,
    required double? temperatureC,
    required String? condition,
    required DateTime? validAt,
  }) =>
      '${_weatherValues(areaCode, temperatureC, condition)} '
      '(old: ${validAt == null ? 'time not given' : sgDayClock(validAt)})';

  /// 'Singapore weather: not available'. No value is shown.
  static String contextWeatherUnavailable(String areaCode) =>
      '${weatherPlaceLabel(areaCode)} weather: not available';

  static String _weatherValues(
    String areaCode,
    double? temperatureC,
    String? condition,
  ) {
    final words = <String>[
      if (temperatureC != null) temperature(temperatureC),
      if (condition != null) weatherConditionLabel(condition),
    ];
    final place = weatherPlaceLabel(areaCode);
    return words.isEmpty ? '$place weather' : '$place ${words.join(', ')}';
  }

  /// 'Public holiday in Johor: Hari Hol Almarhum Sultan Iskandar'.
  static String contextPublicHoliday(String countryCode, List<String> names) {
    final place = holidayPlaceLabel(countryCode);
    return names.isEmpty
        ? 'Public holiday in $place'
        : 'Public holiday in $place: ${names.join(', ')}';
  }

  static const String contextNoPublicHoliday = 'No public holiday today';

  /// 'Holiday calendar not loaded (Singapore)': unknown, not "no holiday".
  static String contextHolidayNotLoaded(String countryCode) =>
      'Holiday calendar not loaded (${holidayPlaceLabel(countryCode)})';

  /// 'School holidays: Singapore, Johor'.
  static String contextSchoolHolidays(List<String> countryCodes) =>
      'School holidays: ${countryCodes.map(holidayPlaceLabel).join(', ')}';

  /// 'School calendar not loaded (Singapore)'.
  static String contextSchoolNotLoaded(String countryCode) =>
      'School calendar not loaded (${holidayPlaceLabel(countryCode)})';

  // Analytics (2.3). With demonstration data every count reads "generated
  // values": the demo rows were generated, not reported by anyone.
  static const String waitsBasisObserved =
      'Reported waiting times, past 7 days';
  static const String waitsBasisObservedDemo =
      'Generated demonstration waiting times, past 7 days';
  static const String waitsBasisFallback =
      'Not enough waiting times recorded yet. Showing congestion levels from the '
      'cameras.';
  static const String waitsBasisNothing =
      'No waiting times and no congestion levels available yet.';

  /// No rule gives a level, and the answer holds waiting times, but too
  /// few for the charts: the line never says that there are none.
  static const String waitsBasisFewNoLevels =
      'Not enough waiting times recorded yet. No congestion levels available '
      'yet.';
  static const String waitsSubject = 'the waiting-time analytics';

  /// '110 reports'; with demonstration data '110 generated values'.
  static String waitsCount(int n, {required bool synthetic}) {
    if (synthetic) {
      return n == 1 ? '1 generated value' : '${count(n)} generated values';
    }
    return n == 1 ? '1 report' : '${count(n)} reports';
  }

  /// 'few reports (12)'; with demonstration data 'few values (12)'.
  static String waitsFew(int n, {required bool synthetic}) =>
      synthetic ? 'few values (${count(n)})' : 'few reports (${count(n)})';

  /// The low-sample mark of a figure for both sides. It names the count of
  /// each checkpoint that has too few ('few reports: BSI 4', 'few reports:
  /// Woodlands 20, BSI 20'), never the count of both checkpoints together:
  /// that count can be large while one side has almost none. The names and
  /// counts are the API's; without a weak checkpoint the mark is the words
  /// alone.
  static String waitsFewLegs(
    List<(String, int)> weakLegs, {
    required bool synthetic,
  }) {
    final word = synthetic ? 'few values' : 'few reports';
    if (weakLegs.isEmpty) {
      return word;
    }
    final counts = weakLegs.map((leg) => '${leg.$1} ${count(leg.$2)}');
    return '$word: ${counts.join(', ')}';
  }

  /// 'No reports' (a day, band or checkpoint without waiting times).
  static String waitsNone({required bool synthetic}) =>
      synthetic ? 'No values' : 'No reports';

  /// 'No reports yet' (a null value of the Today card and the footer).
  static String waitsNoneYet({required bool synthetic}) =>
      synthetic ? 'No values yet' : 'No reports yet';

  /// A share from the API as a whole percent: 0.25 -> '25%'. Formatting
  /// only: the share and both counts come from the API.
  static String waitsPercent(double share) => formatPercent(share);

  /// 'of 160 periods'.
  static String waitsOfPeriods(int levelBuckets) =>
      levelBuckets == 1 ? 'of 1 period' : 'of ${count(levelBuckets)} periods';

  /// '12 periods'.
  static String waitsPeriods(int levelBuckets) =>
      levelBuckets == 1 ? '1 period' : '${count(levelBuckets)} periods';

  /// 'Not enough data (12 periods)'.
  static String waitsNotEnoughData(int levelBuckets) =>
      '$notEnoughData (${waitsPeriods(levelBuckets)})';

  /// '25% of 160 measured 5-minute periods (of 288)'. Every percentage
  /// stands next to its number of measured periods.
  static String waitsShare(double share, int levelBuckets, int windowBuckets) =>
      '${waitsPercent(share)} of ${count(levelBuckets)} measured 5-minute '
      'periods (of ${count(windowBuckets)})';

  /// A chart tooltip of the level fallback: 'Tue 8 Dec: 25% of 160 measured
  /// 5-minute periods (of 288)'; with a null share 'Tue 8 Dec: Not enough
  /// data (12 periods)'.
  static String waitsTipShare(
    String label, {
    required double? share,
    required int levelBuckets,
    required int windowBuckets,
  }) => share == null
      ? '$label: ${waitsNotEnoughData(levelBuckets)}'
      : '$label: ${waitsShare(share, levelBuckets, windowBuckets)}';

  /// A chart tooltip of the observed basis: 'Tue 8 Dec: Woodlands 21.0 min
  /// (96 reports)'; with few reports ', few reports (12)' is added; with no
  /// waiting time 'Tue 8 Dec: Woodlands, No reports'.
  static String waitsTipObserved(
    String label,
    String shortName, {
    required double? minutes,
    required int observationCount,
    required bool lowSample,
    required bool synthetic,
  }) {
    if (minutes == null) {
      return '$label: $shortName, ${waitsNone(synthetic: synthetic)}';
    }
    final few = lowSample
        ? ', ${waitsFew(observationCount, synthetic: synthetic)}'
        : '';
    return '$label: $shortName ${formatMinutes(minutes)} '
        '(${waitsCount(observationCount, synthetic: synthetic)})$few';
  }

  // Summary cards (2.3.1)
  // The texts with "today" take [day]: null while the answer's day is the
  // current Singapore date; otherwise the day of the answer ('Tue 8 Dec'),
  // which then stands in place of the word "today". Figures of another day
  // never stand under "Today".
  /// 'Today, both sides'; 'Tue 8 Dec, both sides'.
  static String waitsTodayLabel({String? day}) =>
      '${day ?? 'Today'}, both sides';
  static const String waitsWeekLabel = '7 days, both sides';
  static const String waitsBusiestLabel = 'Busiest period';

  /// 'Heavy/Severe today'; 'Heavy/Severe, Tue 8 Dec'.
  static String waitsTodayLevelLabel({String? day}) =>
      day == null ? 'Heavy/Severe today' : 'Heavy/Severe, $day';
  static const String waitsWeekLevelLabel = 'Heavy/Severe, 7 days';
  static const String waitsNoLevels = 'No levels yet';

  /// The level block measured bands, and none has a Heavy or Severe share
  /// above 0 (reason `no_high_or_severe_periods`): no band is named.
  static const String waitsNoHeavyPeriods = 'No Heavy or Severe periods';

  /// The legend of the zero mark in a share chart: a measured share of 0.
  /// Words only: a percentage always stands with its measured periods,
  /// which the tooltip of the mark gives.
  static const String waitsZeroShareLegend = 'No period at Heavy or Severe';

  /// The legend of the zero mark in the minutes chart of the day parts: an
  /// average of exactly 0 minutes has a bar of no height.
  static const String waitsZeroMinutesLegend = 'Average of 0 min';

  /// The line above the figures when the answer's day is not the current
  /// Singapore date: 'These figures are for Tue 8 Dec, not for today.'
  static String waitsOtherDay(String day) =>
      'These figures are for $day, not for today.';

  /// 'sum of 2 averages, 110 reports'. Never "average journey": no report
  /// measured a whole journey.
  static String waitsSumOfTwo(int n, {required bool synthetic}) =>
      'sum of 2 averages, ${waitsCount(n, synthetic: synthetic)}';

  // Weekly chart (2.3.2)
  static const String waitsWeeklyTitle = 'Average Waiting Time - Past 7 Days';
  static const String waitsWeeklyLevelTitle =
      'Heavy or Severe Congestion - Past 7 Days';

  /// 'Share of measured 5-minute periods at Heavy or Severe, Woodlands
  /// cameras'.
  static String waitsShareSubtitle(String sourceShortName) =>
      'Share of measured 5-minute periods at Heavy or Severe, $sourceShortName '
      'cameras';

  // Today card (2.3.3)
  /// "Today's Waiting Time"; 'Waiting Time, Tue 8 Dec'.
  static String waitsTodayTitle({String? day}) =>
      day == null ? "Today's Waiting Time" : 'Waiting Time, $day';

  /// "Today's Congestion"; 'Congestion, Tue 8 Dec'.
  static String waitsTodayLevelTitle({String? day}) =>
      day == null ? "Today's Congestion" : 'Congestion, $day';

  /// The title of the Today card in the level fallback when waiting times
  /// of today exist (it then holds minutes and a congestion row): 'Today';
  /// 'Tue 8 Dec'.
  static String waitsTodayMixedTitle({String? day}) => day ?? 'Today';
  static const String waitsRowSgSide = 'Singapore side';
  static const String waitsRowMySide = 'Malaysian side';
  static const String waitsRowBothSides = 'Both sides';

  /// 'Shortest single report'; with demonstration data 'Shortest single
  /// value' (a generated value is never called a report).
  static String waitsRowShortest({required bool synthetic}) =>
      synthetic ? 'Shortest single value' : 'Shortest single report';

  /// 'Longest single report'; with demonstration data 'Longest single
  /// value'.
  static String waitsRowLongest({required bool synthetic}) =>
      synthetic ? 'Longest single value' : 'Longest single report';
  static const String waitsNoteSum = 'sum of the two averages';
  static const String waitsNoteOneCheckpoint = 'at one checkpoint';

  /// 'No waiting times recorded today.' Only for a count of 0.
  static String waitsNoneToday({String? day}) => day == null
      ? 'No waiting times recorded today.'
      : 'No waiting times recorded on $day.';

  /// The level fallback with waiting times of today: '8 reports today. Too
  /// few in the past 7 days to show waiting-time charts.' The count is the
  /// API's; the basis depends on the 7-day count, not on today's.
  static String waitsTodayFew(int n, {required bool synthetic, String? day}) =>
      '${waitsCount(n, synthetic: synthetic)} '
      '${day == null ? 'today' : 'on $day'}. Too few in the past 7 days to '
      'show waiting-time charts.';

  /// The label of the count row: 'Reports'; with demonstration data
  /// 'Generated values'.
  static String waitsRowCount({required bool synthetic}) =>
      synthetic ? 'Generated values' : 'Reports';

  /// '21.0 min (56 reports)'.
  static String waitsMinutesCount(
    double minutes,
    int n, {
    required bool synthetic,
  }) => '${formatMinutes(minutes)} (${waitsCount(n, synthetic: synthetic)})';

  /// 'Heavy or Severe today: 25% of 160 measured 5-minute periods (of 169
  /// so far)'; with a null share 'Heavy or Severe today: Not enough data
  /// (12 periods)'. For an answer of another day: 'Heavy or Severe on Tue
  /// 8 Dec: 25% of 160 measured 5-minute periods (of 288)'.
  static String waitsTodayShare({
    required double? share,
    required int levelBuckets,
    required int windowBuckets,
    String? day,
  }) {
    final lead = day == null
        ? 'Heavy or Severe today'
        : 'Heavy or Severe on $day';
    return share == null
        ? '$lead: ${waitsNotEnoughData(levelBuckets)}'
        : '$lead: ${waitsPercent(share)} of '
              '${count(levelBuckets)} measured 5-minute periods '
              '(of ${count(windowBuckets)}${day == null ? ' so far' : ''})';
  }

  // Day-part chart (2.3.5). The title is the owner's wording.
  static const String waitsDayPartsTitle = 'Peak Hours';
  static const String waitsDayPartsCaption = 'Singapore time, past 28 days';

  /// 'Not enough reports to name a busiest period'.
  static String waitsNoBusiest({required bool synthetic}) => synthetic
      ? 'Not enough values to name a busiest period'
      : 'Not enough reports to name a busiest period';

  // Checkpoint comparison (2.3.4)
  static const String waitsComparisonTitle = 'Checkpoint Comparison';
  static const String waitsComparisonCaption = 'Past 7 days';
  static const String waitsNoCamerasCaption =
      'The Malaysian checkpoints have no cameras.';

  /// The count at the end of a bar: '(96)'.
  static String waitsBarCount(int n) => '(${count(n)})';

  // Footer of Analytics
  /// 'Latest report 8 Dec, 13:40.'; with a null time 'No reports yet'.
  static String waitsLatestReport(
    DateTime? latestObservedAt, {
    required bool synthetic,
  }) {
    if (latestObservedAt == null) {
      return waitsNoneYet(synthetic: synthetic);
    }
    final what = synthetic ? 'Latest generated value' : 'Latest report';
    return '$what ${sgDateClock(latestObservedAt)}.';
  }

  /// 'Latest camera period 14:00.'; with a null time 'No camera period
  /// yet' (no full stop: the footer adds one when a text follows). With
  /// [now] given, a period of another Singapore day is named
  /// with its day ('Latest camera period 8 Dec, 23:55.'), so an old period
  /// never reads as one of today.
  static String waitsLatestCameraPeriod(
    DateTime? latestBucketAt, {
    DateTime? now,
  }) {
    if (latestBucketAt == null) {
      return 'No camera period yet';
    }
    final when = now != null && !sameSgDay(latestBucketAt, now)
        ? sgDateClock(latestBucketAt)
        : sgClock(latestBucketAt);
    return 'Latest camera period $when.';
  }

  /// 'Received 14:05'; an answer received on another Singapore day than
  /// [now] is given with its day ('Received Tue 8 Dec 23:50'), so it never
  /// reads as one of today.
  static String waitsReceived(DateTime receivedAt, {required DateTime now}) =>
      sameSgDay(receivedAt, now)
      ? received(receivedAt)
      : 'Received ${sgDayClock(receivedAt)}';

  // Onboarding (the first-run questions). The same answers are edited on
  // Profile > Travel preferences.
  /// What the travel answers do. Of the answers, the usual direction and
  /// the preferred checkpoint reach the journey; the vehicle is not asked.
  static const String onboardingIntro =
      'These answers set your first journey on $navHome, $navAnalytics and '
      '$navPlanner, when none is saved on this phone yet. They are also the '
      'defaults of "$tripCompare" and are used for your alerts. You can '
      'change them later in $navProfile > Travel preferences.';
  static const String onboardingAlertsHint =
      'Local alerts can be turned on later in $navProfile > Alerts.';

  // Planner (2.4)
  static const String tripLeaveNow = 'Leave now';
  static const String tripPickTime = 'Pick a time';
  static const String tripTimeCaption = 'Time you reach the first checkpoint';
  static const String tripSubmit = 'Calculate Journey';
  static const String tripHistory = 'My plans';
  static const String tripEmpty = 'Choose a time and press Calculate Journey.';
  static const String tripLater = 'Later departures';
  static const String tripColumnTime = 'Time';
  static const String tripColumnBasis = 'Basis';
  static const String tripColumnTotal = 'Total';
  static const String tripBestTime = 'Best time';
  static const String tripDetails = 'Full details';
  static const String tripSavedAsCar = 'Saved in My plans as a car plan.';
  static const String tripCompare = 'Compare both crossings';
  static const String tripNoEstimate =
      'No estimate for this time. The plan was not saved.';
  static const String tripLimit = 'Daily limit reached. Try again tomorrow.';

  /// The title of the folded row under the table of departures. It opens
  /// the API's two notes about the estimate.
  static const String tripNotesTitle = 'About this estimate';

  /// The app's own check before sending: the API refuses such a time.
  static const String tripTimeRangeError =
      'Pick a time no earlier than 5 minutes ago and no more than 31 days '
      'ahead.';

  /// The help lines of the date picker and the time picker.
  static const String tripDateHelp =
      'Date you reach the first checkpoint (Singapore)';
  static const String tripTimeHelp =
      'Time you reach the first checkpoint (SGT)';

  /// An answer kept on screen for a long time is never shown as current.
  static String tripAnswerOld(DateTime receivedAt) =>
      'This answer was received at ${sgDayClock(receivedAt)} and may no longer '
      'be current. Press $tripSubmit for a new one.';

  /// A departure time: '14:05', with the day when it is not today
  /// ('Thu 10 Dec, 14:05').
  static String tripTime(DateTime departureAt, {required DateTime now}) =>
      sameSgDay(departureAt, now)
      ? sgClock(departureAt)
      : '${sgDay(departureAt)}, ${sgClock(departureAt)}';

  /// The heading above the two planner cards: 'For 14:05 today' or 'For
  /// Thu 10 Dec, 14:05'.
  static String tripFor(DateTime requestedAt, {required DateTime now}) =>
      sameSgDay(requestedAt, now)
      ? 'For ${sgClock(requestedAt)} today'
      : 'For ${sgDay(requestedAt)}, ${sgClock(requestedAt)}';

  /// 'Forecast' or 'Usual pattern' (the Basis column).
  static String tripBasis(String estimateBasis) =>
      cardBasisBadge(estimateBasis, paired: false);

  /// The caption under the table, or null for no caption. It names what the
  /// marked departure rests on.
  static String? tripBestCaption({
    required String? rankedBy,
    required String? unavailableReason,
    required String planCheckpointCode,
  }) {
    final short = checkpointShortLabel(planCheckpointCode);
    switch (rankedBy) {
      case RankedByValues.waitingTime:
        return 'Best time: shortest car wait at $short';
      case RankedByValues.congestionLevel:
        return 'Best time: lowest congestion level at $short';
    }
    if (unavailableReason == JourneyRecommendationReasons.rankedByCarWait) {
      return 'Best time is worked out for cars only.';
    }
    return null;
  }

  // "About these figures" sheet (2.7): a bold lead and a short paragraph.
  static const String aboutLevelsLead = 'Levels';
  static const String aboutLevels =
      'Levels (Low, Moderate, Heavy, Severe) come from vehicle counts in camera images '
      'of the Singapore checkpoints.';
  static const String aboutMalaysianLead = 'Malaysian side';
  static const String aboutMalaysian =
      'The Malaysian checkpoints have no cameras. Their level is copied from the paired '
      'Singapore checkpoint. It is an estimate with low confidence.';
  static const String aboutMinutesLead = 'Minutes';
  static const String aboutMinutes =
      'Waiting minutes are model estimates for cars. They appear only when the model has '
      "enough measured waiting times. Until then the app shows the level and 'no "
      "estimate yet'. The range of an estimate is shown when you touch the chart.";
  static const String aboutForecastLead = 'Forecast';
  static const String aboutForecast =
      'Values for +30, +60 and +120 minutes are forecasts. They are not confirmed '
      'outcomes.';
  static const String aboutTotalLead = 'Total';
  static const String aboutTotal =
      'The total is the sum of the two checkpoint estimates, worked out by the server. '
      'It is not the journey time. The drive across the bridge is not estimated.';
  static const String aboutReportsLead = 'Reports';

  /// The lead of A6 while demonstration data is shown: the demonstration
  /// waiting times were generated, not reported by anyone.
  static const String aboutValuesLead = 'Generated values';

  /// The limit is the API's `min_observations`. When the screen has no
  /// analytics answer the number is not known, and none is printed. With
  /// demonstration data ([synthetic]) the text says "generated values" and
  /// never calls a generated value a report.
  static String aboutReports(int? minObservations, {bool synthetic = false}) {
    final mark = synthetic ? 'few values' : 'few reports';
    final few = minObservations == null
        ? 'A figure that rests on few ${synthetic ? 'values' : 'reports'} is '
              "marked as '$mark'. A figure for both sides is marked when "
              'either checkpoint has few.'
        : "Fewer than $minObservations is marked as '$mark'. A figure for "
              'both sides is marked when either checkpoint has fewer than '
              '$minObservations.';
    if (synthetic) {
      return 'In demonstration mode analytics use generated waiting times. Nobody '
          'reported them. Each figure shows how many generated values it rests on. '
          '$few The figure for both sides is the sum of the two checkpoint averages. '
          'Shortest and longest are single values at one checkpoint.';
    }
    return 'Analytics use waiting times that were reported or timed and then accepted. '
        'Each figure shows how many reports it rests on. $few The figure for both sides '
        'is the sum of the two checkpoint averages. Shortest and longest are single '
        'reports at one checkpoint.';
  }

  static const String aboutNoReportsLead = 'No reports';

  /// The lead of A7 while demonstration data is shown.
  static const String aboutNoValuesLead = 'No values';
  static const String aboutNoReports =
      'Where waiting times are missing, analytics show the share of the 5-minute '
      'periods measured by the cameras that were Heavy or Severe. It is a share of the '
      'measured periods, not of the whole day, and it is not a waiting time.';
  static const String aboutDemoLead = 'Demonstration';
  static const String aboutDemo =
      'In demonstration mode every figure is synthetic. It is not real traffic. The '
      'demonstration waiting times are generated, not reported by anyone. The '
      'Malaysian-side demonstration values are generated from the Singapore-side '
      'demonstration traffic.';
  static const String aboutWeatherLead = 'Weather and holidays';
  static const String aboutWeather =
      'Weather is the Open-Meteo model value for the area, not a measurement at the '
      'checkpoint. Malaysian holidays are those of Johor. Weather and holidays are '
      'shown for your information.';
  static const String aboutPlannerLead = 'Planner';
  static const String aboutPlanner =
      'For a time more than 2 hours ahead the planner uses the usual pattern for that '
      "day and hour. It does not react to today's traffic.";
  static const String aboutBestTimeLead = 'Best time';
  static const String aboutBestTime =
      "'Best time' marks the departure with the shortest car wait at the Singapore "
      'checkpoint. When no waits exist it marks the lowest congestion level. It is '
      'worked out for cars only.';
}
