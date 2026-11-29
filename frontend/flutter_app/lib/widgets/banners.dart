import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/widgets/estimate_labels.dart';
import 'package:flutter/material.dart';

/// Shown at the top of a screen for each old answer: the request failed and
/// the last answer is shown, never as current (UI9-7, SCR9-3).
class OldDataBanner extends StatelessWidget {
  const OldDataBanner({
    super.key,
    required this.subject,
    required this.receivedAt,
  });

  final String subject;
  final DateTime receivedAt;

  @override
  Widget build(BuildContext context) {
    return Container(
      key: const Key('banner.old'),
      width: double.infinity,
      color: const Color(0xFFFFE082),
      padding: const EdgeInsets.all(12),
      child: IconTextLine(
        icon: Icons.history,
        color: Colors.black,
        text: AppTexts.oldData(subject, receivedAt),
        style: const TextStyle(color: Colors.black),
      ),
    );
  }
}

/// True when a live answer was received more than twice the refresh
/// interval ago and a refresh of it is running (SCR9-9). That happens after
/// the app or the screen was away for a while: the answer is then marked
/// with an UpdatingBanner until the refresh ends, never shown as current.
bool needsUpdatingMark({
  required DateTime receivedAt,
  required bool isOld,
  required bool refreshing,
  required DateTime now,
  required Duration interval,
}) {
  if (isOld || !refreshing) {
    return false;
  }
  return now.difference(receivedAt) > interval * 2;
}

/// Shown at the top of a screen while it refreshes an answer received long
/// ago (SCR9-9).
class UpdatingBanner extends StatelessWidget {
  const UpdatingBanner({
    super.key,
    required this.subject,
    required this.receivedAt,
  });

  final String subject;
  final DateTime receivedAt;

  @override
  Widget build(BuildContext context) {
    return Container(
      key: const Key('banner.updating'),
      width: double.infinity,
      color: const Color(0xFFFFE082),
      padding: const EdgeInsets.all(12),
      child: IconTextLine(
        icon: Icons.sync,
        color: Colors.black,
        text: AppTexts.updatingOld(subject, receivedAt),
        style: const TextStyle(color: Colors.black),
      ),
    );
  }
}

/// The purple notice of every screen that shows demonstration (synthetic)
/// data (UI9-6). Since 25 November 2026 a screen does not put it into its
/// list: it uses [PinnedDemoNotice], which keeps this banner fixed under the
/// title bar, so the notice stays on the screen when the list is scrolled.
class DemoBanner extends StatelessWidget {
  const DemoBanner({super.key, this.notice});

  /// The API's notice; the same sentence as AppTexts.demoNotice.
  final String? notice;

  @override
  Widget build(BuildContext context) {
    return Container(
      key: const Key('banner.demo'),
      width: double.infinity,
      color: const Color(0xFF6A1B9A),
      padding: const EdgeInsets.all(12),
      child: IconTextLine(
        icon: Icons.science,
        color: Colors.white,
        text: notice ?? AppTexts.demoNotice,
        style: const TextStyle(
          color: Colors.white,
          fontWeight: FontWeight.bold,
        ),
      ),
    );
  }
}

/// Keeps the demonstration notice fixed above [child], the list of a screen
/// (UI9-6 as changed on 25 November 2026, rule PIN-1). A screen uses it as
/// its Scaffold body.
///
/// The notice is a [DemoBanner] outside the list: it sits directly under the
/// title bar, from edge to edge, and does not move when the list scrolls.
/// It cannot be closed. The list below keeps its own padding.
class PinnedDemoNotice extends StatelessWidget {
  const PinnedDemoNotice({
    super.key,
    required this.show,
    this.notice,
    required this.child,
  });

  /// True when demonstration data is on the screen. The screen works this
  /// out from the answers it shows, each time it builds; it is never stored.
  final bool show;

  /// The API's notice; null shows AppTexts.demoNotice.
  final String? notice;

  /// The list of the screen.
  final Widget child;

  @override
  Widget build(BuildContext context) {
    // The same Column is built when `show` is false, with only the list in
    // it. So the list keeps its scroll position and a running pull to
    // refresh when the notice comes or goes.
    return LayoutBuilder(
      builder: (context, constraints) => Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (show)
            ConstrainedBox(
              // Never taller than the body, so the Column cannot overflow.
              constraints: BoxConstraints(maxHeight: constraints.maxHeight),
              child: DemoBanner(notice: notice),
            ),
          Expanded(child: child),
        ],
      ),
    );
  }
}
