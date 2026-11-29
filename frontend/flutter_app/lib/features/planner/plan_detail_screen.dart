// One stored plan, exactly as the user was told when it was made (contract
// PL9-10). A stored plan is personal, so it is not cached.

import 'package:causeway_traffic/core/app_error.dart';
import 'package:causeway_traffic/features/planner/plan_answer_view.dart';
import 'package:causeway_traffic/models/planner_models.dart';
import 'package:causeway_traffic/providers/api_providers.dart';
import 'package:causeway_traffic/widgets/banners.dart';
import 'package:causeway_traffic/widgets/state_views.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

/// GET /planner/{planId} for one plan id. Private to this feature (FL9-4):
/// tests replace plannerApiProvider, never this provider.
final _planProvider = FutureProvider.autoDispose.family<PlanAnswer, int>((
  ref,
  planId,
) async {
  try {
    return await ref.watch(plannerApiProvider).plan(planId);
  } catch (error) {
    throw asAppError(error);
  }
});

const String _notFound = 'Plan not found.';

class PlanDetailScreen extends ConsumerWidget {
  const PlanDetailScreen({super.key, required this.planIdText});

  /// The plan id from the path, as text. Anything that is not a whole
  /// number of 1 or more shows 'Plan not found.' without a request.
  final String planIdText;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final planId = int.tryParse(planIdText);
    if (planId == null || planId < 1) {
      return Scaffold(
        appBar: AppBar(title: const Text('Plan')),
        body: const EmptyState(message: _notFound),
      );
    }
    return Scaffold(
      appBar: AppBar(title: Text('Plan $planId')),
      body: _body(ref, planId),
    );
  }

  Widget _body(WidgetRef ref, int planId) {
    final state = ref.watch(_planProvider(planId));
    // Loading first: after a retry the earlier error is not shown again.
    if (state.isLoading) {
      return const LoadingState();
    }
    final rawError = state.error;
    if (state.hasError && rawError != null) {
      final error = asAppError(rawError);
      if (error.statusCode == 404) {
        return const EmptyState(message: _notFound);
      }
      return ErrorState(
        error: error,
        onRetry: () => ref.invalidate(_planProvider(planId)),
      );
    }
    final answer = state.value;
    if (answer == null) {
      return const LoadingState();
    }
    // UI9-6: the demonstration notice is fixed above the list, so it stays
    // on the screen when the plan is scrolled. The view below builds none.
    return PinnedDemoNotice(
      show: PlanAnswerView.isDemoAnswer(answer),
      notice: answer.notice,
      child: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          PlanAnswerView(
            answer: answer,
            receivedAt: null,
            showDemoBanner: false,
          ),
        ],
      ),
    );
  }
}
