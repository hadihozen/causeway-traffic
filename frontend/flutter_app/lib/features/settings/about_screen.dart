import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/providers/core_providers.dart';
import 'package:causeway_traffic/routing/app_shell.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

// About and data sources (contract ST9-9): the disclaimer, the time zone,
// every data source with its licence, the guest and alert limits, and the
// server the app talks to. The two web addresses are plain text: no link
// opens anything, because no link-opening package is pinned (O9-5).

class AboutScreen extends ConsumerWidget {
  const AboutScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final originText = ref.watch(apiConfigProvider).originText;
    return Scaffold(
      appBar: AppBar(
        title: const Text('About and data sources'),
        actions: const [AppTopActions()],
      ),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          const _Paragraph(AppTexts.disclaimer),
          const _Paragraph(AppTexts.timeZoneNote),
          const _Heading('Data sources'),
          const _Paragraph(AppTexts.attributionLtaFull),
          const _Paragraph(AppTexts.ltaLicenceName),
          const _Paragraph(AppTexts.ltaLicenceUrl),
          const _Paragraph(AppTexts.notEndorsed),
          const _Paragraph(AppTexts.attributionOpenMeteo),
          const _Paragraph(AppTexts.openMeteoUrl),
          const _Paragraph(AppTexts.attributionOsm),
          const _Paragraph(AppTexts.attributionHolidays),
          const _Paragraph(AppTexts.mapPositionsNote),
          const _Heading('Guest accounts'),
          const _Paragraph(AppTexts.guestLimits),
          const _Heading('Alerts'),
          const _Paragraph(AppTexts.alertLimits),
          _Paragraph('Server: $originText'),
        ],
      ),
    );
  }
}

class _Heading extends StatelessWidget {
  const _Heading(this.text);

  final String text;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(top: 16, bottom: 8),
      child: Text(
        text,
        softWrap: true,
        style: Theme.of(context).textTheme.titleMedium,
      ),
    );
  }
}

/// One text of the page, never shortened (UI9-0).
class _Paragraph extends StatelessWidget {
  const _Paragraph(this.text);

  final String text;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: Text(text, softWrap: true),
    );
  }
}
