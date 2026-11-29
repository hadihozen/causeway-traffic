// The body and the answer of POST /observations (Phase 10 contract RP10-8,
// RP10-10). A waiting-time report is a time the user measured: the app
// never works one out and never fills one in.

import 'package:causeway_traffic/core/json_read.dart';
import 'package:causeway_traffic/core/time_format.dart';

/// ObservationCreate: the body of POST /observations for a report (5 of its 6 keys; cleared_at is never sent).
class WaitReportRequest {
  const WaitReportRequest({
    required this.checkpoint,
    required this.direction,
    required this.travelMode,
    required this.joinedAt,
    required this.waitMinutes,
  });

  /// A checkpoint code, for example 'WOODLANDS'.
  final String checkpoint;

  /// 'SG_TO_MY' or 'MY_TO_SG'.
  final String direction;

  /// 'car', 'motorcycle', 'bus' or 'other'.
  final String travelMode;

  /// The moment the user joined the back of the queue (sent as
  /// 'observed_at', in UTC with a 'Z' at the end).
  final DateTime joinedAt;

  /// Whole minutes, 0 to 600. An int, so it is sent as a JSON integer (the
  /// API refuses a number with more than 2 decimal places).
  final int waitMinutes;

  Map<String, Object?> toJson() => {
    'checkpoint': checkpoint,
    'direction': direction,
    'travel_mode': travelMode,
    'observed_at': toApiDateTime(joinedAt),
    'wait_minutes': waitMinutes,
  };
}

/// ObservationResponse (11 keys).
///
/// The stored report as the server returns it. Every value shown after a
/// send comes from here, never from the form.
class WaitReport {
  const WaitReport({
    required this.id,
    required this.checkpoint,
    required this.direction,
    required this.travelMode,
    required this.observedAt,
    required this.clearedAt,
    required this.waitMinutes,
    required this.source,
    required this.qualityStatus,
    required this.reviewedAt,
    required this.createdAt,
  });

  factory WaitReport.fromJson(Map<String, dynamic> json) => WaitReport(
    id: readInt(json, 'id'),
    checkpoint: readString(json, 'checkpoint'),
    direction: readString(json, 'direction'),
    travelMode: readString(json, 'travel_mode'),
    observedAt: readUtc(json, 'observed_at'),
    clearedAt: readUtcOrNull(json, 'cleared_at'),
    waitMinutes: readDouble(json, 'wait_minutes'),
    source: readString(json, 'source'),
    qualityStatus: readString(json, 'quality_status'),
    reviewedAt: readUtcOrNull(json, 'reviewed_at'),
    createdAt: readUtc(json, 'created_at'),
  );

  /// The report number (the row id on the server).
  final int id;
  final String checkpoint;
  final String direction;
  final String travelMode;

  /// When the user joined the queue (UTC).
  final DateTime observedAt;

  /// Always null for a report from the app (field timings only).
  final DateTime? clearedAt;

  /// The API sends a JSON number such as 15.0, so this is a double.
  final double waitMinutes;

  /// 'user_report' for a report from the app (the server decides it).
  final String source;

  /// 'pending', 'accepted', 'flagged' or 'rejected', kept as sent.
  final String qualityStatus;

  /// Null until a person has checked the report.
  final DateTime? reviewedAt;

  /// When the server stored the report (UTC).
  final DateTime createdAt;
}
