import 'package:causeway_traffic/core/texts.dart';
import 'package:flutter/material.dart';

/// Camera counts have no confidence level in the API, so this says so and
/// names the detector the counts come from (UI9-4, F9-4).
class CountsConfidenceLine extends StatelessWidget {
  const CountsConfidenceLine({
    super.key,
    this.detectorStatus,
    this.detectorAccuracy,
  });

  final String? detectorStatus;
  final String? detectorAccuracy;

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: [
        const Text(AppTexts.countsConfidence, softWrap: true),
        Text(
          AppTexts.detectorLine(detectorStatus, detectorAccuracy),
          softWrap: true,
        ),
      ],
    );
  }
}
