import 'package:causeway_traffic/core/texts.dart';
import 'package:flutter/material.dart';

/// The data sources a screen must credit.
enum Attribution { lta, openMeteo, openStreetMap, holidays }

/// One line per data source, in the given order.
class AttributionFooter extends StatelessWidget {
  const AttributionFooter({super.key, required this.sources});

  final List<Attribution> sources;

  static String textOf(Attribution source) {
    switch (source) {
      case Attribution.lta:
        return AppTexts.attributionLtaShort;
      case Attribution.openMeteo:
        return AppTexts.attributionOpenMeteo;
      case Attribution.openStreetMap:
        return AppTexts.attributionOsm;
      case Attribution.holidays:
        return AppTexts.attributionHolidays;
    }
  }

  @override
  Widget build(BuildContext context) {
    final style = Theme.of(context).textTheme.bodySmall;
    return Padding(
      key: const Key('footer.attribution'),
      padding: const EdgeInsets.symmetric(vertical: 12),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          for (final source in sources)
            Text(textOf(source), softWrap: true, style: style),
        ],
      ),
    );
  }
}
