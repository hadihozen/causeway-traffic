// Number formatting (contract TF9-5). These functions only format a value
// the API gave; they never compute a new figure (hard rule 6).

/// 11.2 -> '11.2 min'.
String formatMinutes(double minutes) => '${minutes.toStringAsFixed(1)} min';

/// 17.410903516991194 -> '17.4'.
String formatOneDecimal(double value) => value.toStringAsFixed(1);

/// A share from 0 to 1 as a whole percent: 0.4826 -> '48%'.
String formatPercent(double share) => '${(share * 100).round()}%';
