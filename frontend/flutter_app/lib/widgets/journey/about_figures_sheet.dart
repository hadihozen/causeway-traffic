import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/core/theme.dart';
import 'package:flutter/material.dart';

/// The screen that opens the "About these figures" sheet.
enum AboutTopic { home, analytics, planner }

/// Opens the sheet with the honesty statements of the simple screens
/// (docs/ui_simplify_proposal.md, section 2.7).
///
/// [demo] is true while the screen shows demonstration data: the sheet then
/// says so. [minObservations] is the API's `min_observations` of the
/// analytics answer; without it no number is printed.
Future<void> showAboutFigures(
  BuildContext context, {
  required AboutTopic topic,
  required bool demo,
  int? minObservations,
}) => showModalBottomSheet<void>(
  context: context,
  isScrollControlled: true,
  showDragHandle: true,
  builder: (context) => DraggableScrollableSheet(
    initialChildSize: 0.6,
    minChildSize: 0.3,
    maxChildSize: 0.9,
    expand: false,
    builder: (context, controller) => AboutFiguresSheet(
      topic: topic,
      demo: demo,
      minObservations: minObservations,
      controller: controller,
    ),
  ),
);

/// The content of the sheet: a scrolling list of short paragraphs, each
/// with a bold lead. A plain column of up to eleven paragraphs would
/// overflow on a phone.
class AboutFiguresSheet extends StatelessWidget {
  const AboutFiguresSheet({
    super.key,
    required this.topic,
    required this.demo,
    this.minObservations,
    this.controller,
  });

  final AboutTopic topic;
  final bool demo;
  final int? minObservations;
  final ScrollController? controller;

  /// The statements of this sheet, in order: an id (`A1` to `A11`), the
  /// lead and the text. A8 is shown only with demonstration data; A10 and
  /// A11 only on the Planner. With demonstration data A6 and A7 speak of
  /// "generated values": a generated value is never called a report.
  List<(String, String, String)> get statements => [
    ('A1', AppTexts.aboutLevelsLead, AppTexts.aboutLevels),
    ('A2', AppTexts.aboutMalaysianLead, AppTexts.aboutMalaysian),
    ('A3', AppTexts.aboutMinutesLead, AppTexts.aboutMinutes),
    ('A4', AppTexts.aboutForecastLead, AppTexts.aboutForecast),
    ('A5', AppTexts.aboutTotalLead, AppTexts.aboutTotal),
    (
      'A6',
      demo ? AppTexts.aboutValuesLead : AppTexts.aboutReportsLead,
      AppTexts.aboutReports(minObservations, synthetic: demo),
    ),
    (
      'A7',
      demo ? AppTexts.aboutNoValuesLead : AppTexts.aboutNoReportsLead,
      AppTexts.aboutNoReports,
    ),
    if (demo) ('A8', AppTexts.aboutDemoLead, AppTexts.aboutDemo),
    ('A9', AppTexts.aboutWeatherLead, AppTexts.aboutWeather),
    if (topic == AboutTopic.planner) ...[
      ('A10', AppTexts.aboutPlannerLead, AppTexts.aboutPlanner),
      ('A11', AppTexts.aboutBestTimeLead, AppTexts.aboutBestTime),
    ],
  ];

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    return ListView(
      key: const Key('about.sheet'),
      controller: controller,
      padding: const EdgeInsets.fromLTRB(
        AppSpace.lg,
        0,
        AppSpace.lg,
        AppSpace.xl,
      ),
      children: [
        Text(AppTexts.aboutFigures, style: t.titleLarge, softWrap: true),
        const SizedBox(height: AppSpace.md),
        for (final (id, lead, text) in statements)
          Padding(
            key: Key('about.$id'),
            padding: const EdgeInsets.only(bottom: AppSpace.md),
            child: Text.rich(
              TextSpan(
                children: [
                  TextSpan(
                    text: '$lead. ',
                    style: const TextStyle(fontWeight: FontWeight.w700),
                  ),
                  TextSpan(text: text),
                ],
              ),
              softWrap: true,
              style: t.bodyMedium,
            ),
          ),
        Text(AppTexts.timeZoneNote, style: t.bodySmall, softWrap: true),
      ],
    );
  }
}
