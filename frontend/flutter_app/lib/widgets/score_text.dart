import 'package:causeway_traffic/core/texts.dart';
import 'package:flutter/material.dart';

/// The congestion score (0 to 100). It is a proxy from camera counts and is
/// never shown as a waiting time or in minutes (UI9-8).
class ScoreText extends StatelessWidget {
  const ScoreText({super.key, required this.score});

  final double score;

  @override
  Widget build(BuildContext context) {
    return Text(AppTexts.score(score), softWrap: true);
  }
}
