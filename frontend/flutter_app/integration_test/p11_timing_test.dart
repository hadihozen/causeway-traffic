// Phase 11 timing test (contract 4.3, figure E2E-1): app request to
// displayed result on the emulator, against the DEMONSTRATION API only.
//
// Run it ONLY against the demonstration API on port 8001 (started by
// python -m app.demo.launcher start; synthetic data):
//   flutter test integration_test/p11_timing_test.dart -d emulator-5554
//     --dart-define=API_BASE_URL=http://10.0.2.2:8001
// The test refuses every other API_BASE_URL before any request. It never
// talks to the real API or to the test-mode API.
//
// Since the UI simplification of 9 December 2026 the screen that is timed
// (the four checkpoint cards, fed by GET /traffic/current and GET
// /predictions/current) is the page "All checkpoints", opened from Home
// with the button home.openOverview. The test opens that page and stays on
// it for the 20 refresh repeats.
//
// What is timed:
// - first display (1 sample): from the tap on "Skip for now" until the
//   WOODLANDS and TUAS cards are shown and no loading state is on screen.
//   NOTE: since 9 December 2026 the way to the cards goes through the new
//   Home: the sample includes the time until Home is shown and its page
//   change has ended, and the tap on "All checkpoints" (made by this test
//   as soon as that is possible). It is therefore a longer interval than
//   the "first" figure recorded before that date and must not be compared
//   with it or mixed into it. The P11DETAIL line of the sample gives, as
//   overview_ms, the part from the tap on "All checkpoints" to the cards;
// - refresh (20 repeats, the main figure), named "pull released to refresh
//   indicator gone". Each repeat is started with RefreshIndicatorState.show(),
//   which runs the same path as a released pull: the snap animation, then
//   onRefresh (the two GET requests), then the hide animation. The time
//   stops when onRefresh has finished AND the indicator is gone AND the
//   WOODLANDS card is shown AND nothing is loading. So it INCLUDES the
//   indicator's own animations. After the time has stopped (not timed), the
//   list is moved down with ScrollPosition.jumpTo (no drag, so no new pull)
//   until the TUAS card is built, and back to the top. The repeat is ok only
//   when the TUAS card was found and no error line was shown.
// The old cards stay on screen during a refresh, so the cards alone prove
// nothing; the indicator must also be gone and onRefresh must have finished.
//
// Fix step of Phase 11: the first version stopped only when BOTH cards were
// built. With the forecasts drawn, the WOODLANDS card fills the screen and
// the list builds the TUAS card only when it comes near the screen, so all
// 20 repeats ran to the 30 s limit. Each repeat now also prints a
// diagnostic line:
//   P11DETAIL kind=refresh i=<n> stopped=.. finished=.. indicator=..
//     woodlands=.. tuas_in_list=.. loading=.. error=..
//
// The page's timer refreshes every 60 s and a refresh joins a load that is
// already running, which would give a shorter time. Each repeat whose start
// is within 2 s of an estimated 60 s tick (counted from the first display)
// is flagged tick=true; the summary gives the figures with and without them.
// A repeat that shows an error, or takes over 30 s, is ok=false: it is
// reported, never dropped. Pumps run in 16 ms steps (it never waits for the
// screen to settle: indicators and timers never settle).
//
// Output lines (read by python -m app.evaluation.timing_summary):
//   P11TIMING kind=<first|refresh> i=<n> ms=<value> ok=<true|false> tick=<true|false>
//
// The guest account it creates is in the DEMONSTRATION database only.

// ignore_for_file: avoid_print

import 'dart:math' as math;

import 'package:causeway_traffic/config/api_config.dart';
import 'package:causeway_traffic/config/app_info.dart';
import 'package:causeway_traffic/main.dart' as app;
import 'package:causeway_traffic/services/token_storage.dart';
import 'package:causeway_traffic/widgets/state_views.dart';
import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

const String _requiredBaseUrl = 'http://10.0.2.2:8001';
const int _repeats = 20;
const Duration _step = Duration(milliseconds: 16);
const Duration _limit = Duration(seconds: 30);
const Duration _pause = Duration(seconds: 3);

/// When "All checkpoints" is not on screen this long after the tap on its
/// button, the tap is taken as missed and made again.
const Duration _reopenAfter = Duration(seconds: 2);
const int _tickMs = 60000;
const int _tickMarginMs = 2000;

bool _shown(String key) => find.byKey(Key(key)).evaluate().isNotEmpty;

bool _cardShown(String code) => _shown('home.card.$code');

bool _loading() => find.byType(LoadingState).evaluate().isNotEmpty;

/// Both cards are on screen and nothing is loading.
bool _homeShown() =>
    _shown('home.card.WOODLANDS') &&
    _shown('home.card.TUAS') &&
    find.byType(LoadingState).evaluate().isEmpty;

/// An error line or the full error state is on screen (the page "All
/// checkpoints": its two error lines were renamed from home.* to
/// overview.*).
bool _errorShown() =>
    _shown('overview.trafficError') ||
    _shown('overview.forecastError') ||
    find.byType(ErrorState).evaluate().isNotEmpty;

/// The new Home is on screen, its button "All checkpoints" is built and the
/// page change that brought Home has ended (a tap during it could miss).
bool _homeReady() {
  if (!_shown('home.selection') || !_shown('home.openOverview')) {
    return false;
  }
  // The route of the shell (the bottom bar or the side rail is part of it).
  final bar = find.byKey(const Key('nav.home')).evaluate();
  if (bar.isEmpty) {
    return false;
  }
  return ModalRoute.of(bar.first)?.animation?.isCompleted ?? true;
}

bool _indicatorShown() =>
    find.byType(RefreshProgressIndicator).evaluate().isNotEmpty;

/// The scroll position of the list of "All checkpoints" (inside its
/// RefreshIndicator).
ScrollPosition _homeList(WidgetTester tester) => tester
    .state<ScrollableState>(
      find
          .descendant(
            of: find.byKey(const Key('overview.refresh')),
            matching: find.byType(Scrollable),
          )
          .first,
    )
    .position;

/// Not timed: moves the list down until the TUAS card is built, then back
/// to the top. jumpTo sends no drag, so it never starts a new pull.
Future<bool> _tuasInList(WidgetTester tester) async {
  final position = _homeList(tester);
  var found = _cardShown('TUAS');
  var moves = 0;
  while (!found && position.pixels < position.maxScrollExtent && moves < 50) {
    position.jumpTo(
      math.min(position.pixels + 300.0, position.maxScrollExtent),
    );
    await tester.pump(_step);
    found = _cardShown('TUAS');
    moves++;
  }
  position.jumpTo(0.0);
  await tester.pump(_step);
  return found;
}

String _ms(Stopwatch watch) =>
    (watch.elapsedMicroseconds / 1000.0).toStringAsFixed(1);

void _mark(String kind, int index, String ms, bool ok, bool tick) {
  print('P11TIMING kind=$kind i=$index ms=$ms ok=$ok tick=$tick');
}

/// True when a repeat that starts at `sinceFirstMs` (milliseconds after the
/// first display) is within 2 s of an estimated 60 s tick of the page's
/// timer.
bool _nearTick(int sinceFirstMs) {
  final rest = sinceFirstMs % _tickMs;
  final distance = rest < _tickMs - rest ? rest : _tickMs - rest;
  return sinceFirstMs >= _tickMs - _tickMarginMs && distance <= _tickMarginMs;
}

Future<void> _waitFor(WidgetTester tester, Finder finder) async {
  final watch = Stopwatch()..start();
  while (watch.elapsed < _limit) {
    await tester.pump(_step);
    if (finder.evaluate().isNotEmpty) {
      return;
    }
  }
  fail('Not found within 30 s: $finder');
}

Future<void> _idle(WidgetTester tester, Duration duration) async {
  final watch = Stopwatch()..start();
  while (watch.elapsed < duration) {
    await tester.pump(_step);
  }
}

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('P11 E2E-1 first display and 20 refreshes on the demo API', (
    tester,
  ) async {
    // The guard comes first, before any request: the demonstration API only.
    if (kApiBaseUrlDefine != _requiredBaseUrl) {
      fail('Run only with API_BASE_URL=$_requiredBaseUrl (demonstration API)');
    }
    final origin = ApiConfig.fromEnvironment().origin;
    if (origin.host != '10.0.2.2' || origin.port != 8001) {
      fail('Run only against the demonstration API on port 8001');
    }

    // A clean start: no tokens, no cached answers.
    const secure = FlutterSecureStorage();
    for (final key in const [
      TokenStorage.accessKey,
      TokenStorage.refreshKey,
      TokenStorage.kindKey,
      TokenStorage.originKey,
    ]) {
      await secure.delete(key: key);
    }
    final prefs = await SharedPreferences.getInstance();
    await prefs.clear();

    await app.main();

    await _waitFor(tester, find.byKey(const Key('welcome.guest')));
    await tester.tap(find.byKey(const Key('welcome.guest')));
    await _waitFor(tester, find.byKey(const Key('onboarding.skip')));

    // First display: from the tap on "Skip for now". The way to the cards
    // goes through the new Home: as soon as Home is shown and its page
    // change has ended, its button "All checkpoints" is tapped.
    final first = Stopwatch();
    final overview = Stopwatch();
    await tester.tap(find.byKey(const Key('onboarding.skip')));
    first.start();
    var opened = false;
    var firstOk = false;
    while (first.elapsed < _limit) {
      await tester.pump(_step);
      if (!opened) {
        if (_homeReady()) {
          final open = find.byKey(const Key('home.openOverview'));
          await tester.ensureVisible(open);
          await tester.pump(_step);
          // The answers of Home can move the button between the scroll and
          // this frame, also below the end of the list (review finding R24
          // of 9 December 2026). It is tapped only in a frame in which a
          // tap reaches it; otherwise the next round scrolls to it again.
          // The test does not wait for Home to settle: that would change
          // the interval that is measured.
          if (open.hitTestable().evaluate().isNotEmpty) {
            await tester.tap(open);
            overview
              ..reset()
              ..start();
            opened = true;
          }
        }
        continue;
      }
      if (!_shown('overview.refresh') && overview.elapsed > _reopenAfter) {
        // The tap opened nothing (the page is pushed by the tap itself, so
        // it would be there by now): scroll and tap again.
        overview.stop();
        opened = false;
        continue;
      }
      if (_homeShown()) {
        firstOk = !_errorShown();
        break;
      }
    }
    first.stop();
    overview.stop();
    _mark('first', 0, _ms(first), firstOk, false);
    print(
      'P11DETAIL kind=first i=0 woodlands=${_cardShown('WOODLANDS')} '
      'tuas=${_cardShown('TUAS')} loading=${_loading()} '
      'forecast_text=${find.textContaining('minute forecast').evaluate().isNotEmpty} '
      'error=${_errorShown()} overview_opened=$opened '
      'overview_ms=${opened ? _ms(overview) : 'none'}',
    );
    final sinceFirst = Stopwatch()..start();
    expect(
      firstOk,
      isTrue,
      reason: '"All checkpoints" was not shown without an error',
    );

    // Let a refresh that is still running end before the first repeat.
    await _idle(tester, _pause);

    var failures = 0;
    for (var index = 1; index <= _repeats; index++) {
      while (_indicatorShown()) {
        await tester.pump(_step);
      }
      final tick = _nearTick(sinceFirst.elapsedMilliseconds);
      final state = tester.state<RefreshIndicatorState>(
        find.byKey(const Key('overview.refresh')),
      );
      var finished = false;
      final watch = Stopwatch()..start();
      final refreshing = state.show().then((_) => finished = true);
      var stopped = false;
      while (watch.elapsed < _limit) {
        await tester.pump(_step);
        if (finished &&
            !_indicatorShown() &&
            _cardShown('WOODLANDS') &&
            !_loading()) {
          stopped = true;
          break;
        }
      }
      watch.stop();
      final errorSeen = _errorShown();
      final indicator = _indicatorShown();
      final woodlands = _cardShown('WOODLANDS');
      final loading = _loading();
      // Not timed: the TUAS card lies below the WOODLANDS card.
      final tuas = await _tuasInList(tester);
      final ok = stopped && !errorSeen && tuas;
      _mark('refresh', index, _ms(watch), ok, tick);
      print(
        'P11DETAIL kind=refresh i=$index stopped=$stopped finished=$finished '
        'indicator=$indicator woodlands=$woodlands tuas_in_list=$tuas '
        'loading=$loading error=$errorSeen',
      );
      if (!ok) {
        failures++;
      }
      if (finished) {
        await refreshing;
      }
      await _idle(tester, _pause);
    }
    expect(failures, 0, reason: 'some refresh repeats failed (see P11TIMING)');
  });
}
