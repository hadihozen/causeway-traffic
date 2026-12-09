import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/core/labels.dart';
import 'package:causeway_traffic/core/texts.dart';
import 'package:causeway_traffic/models/api_codes.dart';
import 'package:causeway_traffic/models/user_models.dart';
import 'package:causeway_traffic/providers/journey_selection_provider.dart';
import 'package:causeway_traffic/providers/session_provider.dart';
import 'package:causeway_traffic/providers/user_settings_providers.dart';
import 'package:causeway_traffic/routing/routes.dart';
import 'package:causeway_traffic/widgets/state_views.dart';
import 'package:causeway_traffic/widgets/glass/glass.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

// The four travel questions (contract ON9-1 to ON9-5).
//
// First mode (/onboarding, after a NEW account): "A few questions", with a
// Skip button; saving or skipping lets the router open Home.
// Edit mode (/settings/preferences): "Travel preferences", saved and closed.
// Every answer may stay empty (null = not answered).
//
// What the answers do (the intro of the first mode says the same):
// - The save of the FIRST mode also stores the shared journey selection of
//   Home, Analytics and Planner from the usual direction and the preferred
//   checkpoint, but only when no selection is stored on the phone yet (no
//   request). The vehicle is not asked, so it stays the default.
//   The save of the edit mode never touches the journey: that page shows
//   no intro, so nothing on it would say that the other tabs change.
// - They are the defaults of the old form "Compare both crossings" and are
//   read by the alert check.

const List<String> _commuterTypes = [
  'daily_commuter',
  'frequent_traveller',
  'occasional_traveller',
  'tourist',
];

const List<String> _travelPeriods = [
  'night',
  'morning',
  'afternoon',
  'evening',
  'varies',
];

/// How long a save waits for the phone's store before it goes on without
/// the first journey.
const Duration _seedWait = Duration(seconds: 2);

class OnboardingScreen extends ConsumerStatefulWidget {
  const OnboardingScreen({super.key, this.editMode = false});

  final bool editMode;

  @override
  ConsumerState<OnboardingScreen> createState() => _OnboardingScreenState();
}

class _OnboardingScreenState extends ConsumerState<OnboardingScreen> {
  String? _commuterType;
  String? _usualDirection;
  String? _preferredCheckpoint;
  String? _travelPeriod;

  /// True once the answers were filled from the server's answer. The user's
  /// choices are never overwritten after that.
  bool _prefilled = false;
  bool _saving = false;
  AppError? _saveError;

  void _prefill(Preferences value) {
    if (_prefilled) return;
    _prefilled = true;
    _commuterType = value.commuterType;
    _usualDirection = value.usualDirection;
    _preferredCheckpoint = value.preferredCheckpointCode;
    _travelPeriod = value.usualTravelPeriod;
  }

  Future<void> _save() async {
    setState(() {
      _saving = true;
      _saveError = null;
    });
    final value = Preferences(
      commuterType: _commuterType,
      usualDirection: _usualDirection,
      preferredCheckpointCode: _preferredCheckpoint,
      usualTravelPeriod: _travelPeriod,
      onboardingCompleted: true,
      updatedAt: null,
    );
    try {
      await ref.read(preferencesProvider.notifier).save(value);
    } catch (error) {
      if (!mounted) return;
      // The answers stay on screen so the user can try again.
      setState(() {
        _saving = false;
        _saveError = asAppError(error);
      });
      return;
    }
    if (!mounted) return;
    if (!widget.editMode) {
      // First mode only (its intro says so): the saved answers become the
      // first journey, unless the phone already holds one. This reads and
      // writes the phone's own store only. A store that does not answer
      // never keeps the user on this screen.
      await ref
          .read(journeySelectionProvider.notifier)
          .seedFromAnswers(
            usualDirection: value.usualDirection,
            preferredCheckpointCode: value.preferredCheckpointCode,
          )
          .timeout(_seedWait, onTimeout: () => false);
      if (!mounted) return;
      setState(() => _saving = false);
      // The redirect then opens Home.
      ref.read(sessionProvider.notifier).markOnboardingDone();
      return;
    }
    // Edit mode (Profile > Travel preferences): the journey of Home,
    // Analytics and Planner is left as it is.
    setState(() => _saving = false);
    ScaffoldMessenger.of(context)
        .showSnackBar(const SnackBar(content: Text('Preferences saved.')));
    if (context.canPop()) {
      context.pop();
    } else {
      context.go(AppRoutes.settings);
    }
  }

  void _skip() {
    // No request: the answers stay empty on the server.
    ref.read(sessionProvider.notifier).markOnboardingDone();
  }

  @override
  Widget build(BuildContext context) {
    final preferences = ref.watch(preferencesProvider);
    final List<Widget> content;
    if (preferences.hasError && !preferences.isLoading) {
      content = [
        ErrorState(
          error: asAppError(preferences.error!),
          onRetry: () => ref.invalidate(preferencesProvider),
        ),
      ];
    } else if (preferences.hasValue && !preferences.hasError) {
      _prefill(preferences.value!);
      content = _questions(context);
    } else {
      content = const [LoadingState()];
    }
    return Scaffold(
      appBar: AppBar(
        title: Text(widget.editMode ? 'Travel preferences' : 'A few questions'),
        // First mode only. In the app bar, so Skip is always in view: while
        // the answers load, after an error and above the questions.
        actions: [
          if (!widget.editMode)
            TextButton(
              key: const Key('onboarding.skip'),
              onPressed: _saving ? null : _skip,
              child: const Text('Skip for now'),
            ),
        ],
      ),
      body: SafeArea(
        child: ListView(
          // Centred, at most 520 wide on tablets and desktop.
          padding: formPadding(context, 16),
          children: [
            if (!widget.editMode) ...[
              const Text(
                AppTexts.onboardingIntro,
                key: Key('onboarding.intro'),
                softWrap: true,
              ),
              const SizedBox(height: 16),
            ],
            ...content,
            if (!widget.editMode) ...[
              const SizedBox(height: 16),
              const Text(
                AppTexts.onboardingAlertsHint,
                key: Key('onboarding.alertsHint'),
                softWrap: true,
              ),
            ],
          ],
        ),
      ),
    );
  }

  List<Widget> _questions(BuildContext context) {
    final error = _saveError;
    return [
      _Question(
        title: 'How do you travel across?',
        keyPrefix: 'onboarding.commuter',
        values: _commuterTypes,
        labelOf: commuterTypeLabel,
        selected: _commuterType,
        enabled: !_saving,
        onChanged: (value) => setState(() => _commuterType = value),
      ),
      _Question(
        title: 'Which way do you usually go?',
        keyPrefix: 'onboarding.direction',
        values: Directions.all,
        labelOf: directionLabel,
        selected: _usualDirection,
        enabled: !_saving,
        onChanged: (value) => setState(() => _usualDirection = value),
      ),
      _Question(
        title: 'Which checkpoint do you prefer?',
        keyPrefix: 'onboarding.checkpoint',
        values: kCheckpointCodes,
        labelOf: checkpointLabel,
        selected: _preferredCheckpoint,
        enabled: !_saving,
        onChanged: (value) => setState(() => _preferredCheckpoint = value),
      ),
      _Question(
        title: 'When do you usually travel?',
        keyPrefix: 'onboarding.period',
        values: _travelPeriods,
        labelOf: travelPeriodLabel,
        selected: _travelPeriod,
        enabled: !_saving,
        onChanged: (value) => setState(() => _travelPeriod = value),
      ),
      const SizedBox(height: 8),
      FilledButton(
        key: const Key('onboarding.save'),
        onPressed: _saving ? null : _save,
        child: const Text('Save'),
      ),
      if (_saving) ...[
        const SizedBox(height: 12),
        const Center(child: CircularProgressIndicator()),
      ],
      if (error != null) ...[
        const SizedBox(height: 12),
        Text(
          error.userMessage,
          key: const Key('onboarding.error'),
          softWrap: true,
          style: TextStyle(color: Theme.of(context).colorScheme.error),
        ),
      ],
    ];
  }
}

/// One question: a heading and a row of chips. Tapping the selected chip
/// clears the answer.
class _Question extends StatelessWidget {
  const _Question({
    required this.title,
    required this.keyPrefix,
    required this.values,
    required this.labelOf,
    required this.selected,
    required this.enabled,
    required this.onChanged,
  });

  final String title;
  final String keyPrefix;
  final List<String> values;
  final String Function(String value) labelOf;
  final String? selected;
  final bool enabled;
  final ValueChanged<String?> onChanged;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            title,
            softWrap: true,
            style: Theme.of(context).textTheme.titleMedium,
          ),
          const SizedBox(height: 8),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              for (final value in values)
                ChoiceChip(
                  key: Key('$keyPrefix.$value'),
                  label: Text(labelOf(value)),
                  selected: selected == value,
                  onSelected: enabled
                      ? (_) => onChanged(selected == value ? null : value)
                      : null,
                ),
            ],
          ),
        ],
      ),
    );
  }
}
