import 'package:intl/intl.dart';

// Times on screen are Singapore time (SGT). Singapore is UTC+8 all year,
// with no daylight saving, so no time-zone package is needed (contract TF9-3).

/// The offset of Singapore time from UTC.
const Duration kSgOffset = Duration(hours: 8);

final DateFormat _dateTimeFormat = DateFormat('d MMM yyyy, HH:mm', 'en_US');
final DateFormat _clockFormat = DateFormat('HH:mm', 'en_US');
final DateFormat _dateFormat = DateFormat('d MMM yyyy', 'en_US');
final RegExp _ymd = RegExp(r'^(\d{4})-(\d{2})-(\d{2})$');

/// '22 Nov 2026, 00:20 SGT' (the SGT wall clock of the instant).
String formatSg(DateTime instant) =>
    '${_dateTimeFormat.format(toSgWallClock(instant))} SGT';

/// '00:20 SGT'.
String formatSgClock(DateTime instant) =>
    '${_clockFormat.format(toSgWallClock(instant))} SGT';

/// '2026-11-16' -> '16 Nov 2026'; returns the input unchanged if it is not
/// a valid YYYY-MM-DD date.
String formatApiDate(String ymd) {
  final match = _ymd.firstMatch(ymd);
  if (match == null) {
    return ymd;
  }
  final year = int.parse(match.group(1)!);
  final month = int.parse(match.group(2)!);
  final day = int.parse(match.group(3)!);
  final date = DateTime.utc(year, month, day);
  if (date.year != year || date.month != month || date.day != day) {
    return ymd;
  }
  return _dateFormat.format(date);
}

/// The SGT wall clock of an instant, as a UTC-flagged DateTime (for pickers
/// and labels).
DateTime toSgWallClock(DateTime instant) => instant.toUtc().add(kSgOffset);

/// The instant of an SGT wall-clock time.
DateTime sgWallClockToUtc(int year, int month, int day, int hour, int minute) =>
    DateTime.utc(year, month, day, hour, minute).subtract(kSgOffset);

/// What the app sends: instant.toUtc().toIso8601String() (ends with 'Z').
String toApiDateTime(DateTime instant) => instant.toUtc().toIso8601String();
