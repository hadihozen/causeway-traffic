import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/core/theme.dart';
import 'package:causeway_traffic/models/api_codes.dart';
import 'package:causeway_traffic/models/journey_models.dart';
import 'package:flutter/material.dart';

/// What kind of fact an item of the weather and holiday line is.
enum ContextItemKind { weather, publicHoliday, schoolHoliday }

/// One short item of the weather and holiday line.
@immutable
class ContextItem {
  const ContextItem({
    required this.id,
    required this.kind,
    required this.text,
    this.muted = false,
  });

  /// The end of the item's key, for example `weather.SG`, `holiday.MY`,
  /// `holiday.none` or `school`.
  final String id;
  final ContextItemKind kind;
  final String text;

  /// An old weather value: shown in the muted text style.
  final bool muted;
}

/// The weather now and the holidays of today as one wrapped line of short
/// items (docs/ui_simplify_proposal.md, section 2.2.4), built from the
/// answer of GET /journey/context.
///
/// It shows the day's facts only. It makes no statement about any effect on
/// traffic. A weather value is the weather provider's model value for the
/// area with the time it is valid for; an old value is marked "old" with its
/// day; a value that is too old or missing reads "not available" and shows
/// no number. An unknown calendar reads "not loaded", never "no holiday".
/// The Malaysian entries are Johor's calendar, so the line says "Johor".
///
/// Keys: `home.context` on the line and `home.context.<id>` on each item
/// (see [ContextItem.id]).
class WeatherHolidaySummary extends StatelessWidget {
  const WeatherHolidaySummary({super.key, required this.data, this.now});

  final JourneyContext data;

  /// The current time. With it, the valid time of a weather value that is
  /// not on today's Singapore date is printed with its day.
  final DateTime? now;

  /// True while the line shows a weather item with values (a temperature
  /// or a weather word). Home then credits the weather provider.
  static bool showsWeatherValue(JourneyContext data) => data.weather.any(
    (w) =>
        (w.status == WeatherStatuses.ok || w.status == WeatherStatuses.stale) &&
        (w.temperatureC != null || w.condition != null),
  );

  /// The items of the line, in order: the weather of each area, the public
  /// holidays, the school holidays. Texts only: nothing is worked out here.
  static List<ContextItem> itemsOf(JourneyContext data, {DateTime? now}) {
    final items = <ContextItem>[];

    for (final w in data.weather) {
      final id = 'weather.${w.areaCode}';
      if (w.status == WeatherStatuses.ok) {
        items.add(
          ContextItem(
            id: id,
            kind: ContextItemKind.weather,
            text: AppTexts.contextWeatherOk(
              areaCode: w.areaCode,
              temperatureC: w.temperatureC,
              condition: w.condition,
              validAt: w.validAt,
              now: now,
            ),
          ),
        );
      } else if (w.status == WeatherStatuses.stale) {
        items.add(
          ContextItem(
            id: id,
            kind: ContextItemKind.weather,
            text: AppTexts.contextWeatherStale(
              areaCode: w.areaCode,
              temperatureC: w.temperatureC,
              condition: w.condition,
              validAt: w.validAt,
            ),
            muted: true,
          ),
        );
      } else {
        // 'unavailable', or a status this app does not know: no value.
        items.add(
          ContextItem(
            id: id,
            kind: ContextItemKind.weather,
            text: AppTexts.contextWeatherUnavailable(w.areaCode),
          ),
        );
      }
    }

    // Public holidays: one item per country that has one or whose calendar
    // is not loaded. "No public holiday today" only when every country
    // says no.
    final holidays = data.holidays;
    var everyCountrySaysNo = holidays.isNotEmpty;
    for (final h in holidays) {
      final isHoliday = h.isPublicHoliday;
      if (isHoliday == null) {
        everyCountrySaysNo = false;
        items.add(
          ContextItem(
            id: 'holiday.${h.countryCode}',
            kind: ContextItemKind.publicHoliday,
            text: AppTexts.contextHolidayNotLoaded(h.countryCode),
          ),
        );
      } else if (isHoliday) {
        everyCountrySaysNo = false;
        items.add(
          ContextItem(
            id: 'holiday.${h.countryCode}',
            kind: ContextItemKind.publicHoliday,
            text: AppTexts.contextPublicHoliday(h.countryCode, h.holidayNames),
          ),
        );
      }
    }
    if (everyCountrySaysNo) {
      items.add(
        const ContextItem(
          id: 'holiday.none',
          kind: ContextItemKind.publicHoliday,
          text: AppTexts.contextNoPublicHoliday,
        ),
      );
    }

    // School holidays: the countries that have them in one item; nothing
    // when every country says no; "not loaded" for an unknown calendar.
    final inSchoolHoliday = <String>[
      for (final h in holidays)
        if (h.isSchoolHoliday == true) h.countryCode,
    ];
    if (inSchoolHoliday.isNotEmpty) {
      items.add(
        ContextItem(
          id: 'school',
          kind: ContextItemKind.schoolHoliday,
          text: AppTexts.contextSchoolHolidays(inSchoolHoliday),
        ),
      );
    }
    for (final h in holidays) {
      if (h.isSchoolHoliday == null) {
        items.add(
          ContextItem(
            id: 'school.${h.countryCode}',
            kind: ContextItemKind.schoolHoliday,
            text: AppTexts.contextSchoolNotLoaded(h.countryCode),
          ),
        );
      }
    }
    return items;
  }

  static IconData _iconOf(ContextItemKind kind) => switch (kind) {
    ContextItemKind.weather => Icons.cloud_outlined,
    ContextItemKind.publicHoliday => Icons.event_outlined,
    ContextItemKind.schoolHoliday => Icons.school_outlined,
  };

  @override
  Widget build(BuildContext context) {
    final p = AppPalette.of(context);
    // The small text style of the theme is already the muted one. A value
    // that is current stands in the normal text colour, so an old value in
    // the muted style can be told from it.
    final muted = Theme.of(context).textTheme.bodySmall
        ?.copyWith(color: p.textMuted);
    final style = muted?.copyWith(color: p.text);
    return Wrap(
      key: const Key('home.context'),
      spacing: AppSpace.md,
      runSpacing: AppSpace.xs,
      children: [
        for (final item in itemsOf(data, now: now))
          Row(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Padding(
                padding: const EdgeInsets.only(top: 1, right: 4),
                child: Icon(_iconOf(item.kind), size: 14, color: p.textMuted),
              ),
              Flexible(
                child: Text(
                  item.text,
                  key: Key('home.context.${item.id}'),
                  softWrap: true,
                  style: item.muted ? muted : style,
                ),
              ),
            ],
          ),
      ],
    );
  }
}
