/// Where the app gets the current time (contract TF9-1). Tests use a fake.
abstract interface class Clock {
  /// The current instant, in UTC.
  DateTime nowUtc();
}

/// The phone's clock.
class SystemClock implements Clock {
  const SystemClock();

  @override
  DateTime nowUtc() => DateTime.now().toUtc();
}
