"""Tests of the persistence baseline: app/forecasting/predictors.py (Phase 7 contract 7.1,
PERS-1 and PRED-1).

Persistence is the baseline printed in every final comparison (it is never a
candidate), so its answers are checked here by hand on MADE-UP windows. No
database is used and nothing here is a project result.
"""

from datetime import UTC, datetime, timedelta

import numpy as np

from app.forecasting.predictors import NO_ANSWER, PersistencePredictor, WindowInput
from app.ml.forecast_rules import HORIZON_MINUTES

ANCHOR = datetime(2026, 9, 2, 0, 0, tzinfo=UTC)


def madeup_window(observed_class: int, previous_class: int) -> WindowInput:
    """A MADE-UP window with the given latest and previous class (-1 = masked)."""
    return WindowInput(
        pair=("WOODLANDS", "SG_TO_MY"),
        anchor=ANCHOR,
        steps=np.zeros((24, 39), dtype=np.float32),
        target_calendar=np.zeros((4, 14), dtype=np.float32),
        target_starts=tuple(ANCHOR + timedelta(minutes=m) for m in HORIZON_MINUTES),
        target_day_types=("WORKING_DAY",) * 4,
        target_local_hours=(8, 8, 9, 10),
        latest_is_missing=observed_class < 0,
        observed_class=observed_class,
        previous_class=previous_class,
    )


def test_persistence_repeats_the_latest_class_at_every_horizon_without_a_wait() -> None:
    """PERS-1: observed class 2 (HIGH) -> one-hot (0, 0, 1, 0) at all four horizons, no wait."""
    (answer,) = PersistencePredictor().predict([madeup_window(2, 0)])

    assert len(answer) == len(HORIZON_MINUTES)
    for output in answer:
        assert output.probabilities == (0.0, 0.0, 1.0, 0.0)
        assert output.wait is None


def test_a_masked_latest_bucket_uses_the_class_before() -> None:
    """PERS-1: the latest bucket masked (-1), the one before MODERATE -> (0, 1, 0, 0)."""
    (answer,) = PersistencePredictor().predict([madeup_window(-1, 1)])

    assert all(output.probabilities == (0.0, 1.0, 0.0, 0.0) for output in answer)


def test_both_buckets_masked_give_no_answer() -> None:
    """PRED-1, PERS-1: latest and previous masked -> four NO_ANSWER outputs (it abstains)."""
    (answer,) = PersistencePredictor().predict([madeup_window(-1, -1)])

    assert answer == (NO_ANSWER,) * len(HORIZON_MINUTES)


def test_the_answers_keep_the_input_order_and_the_type_is_persistence() -> None:
    """PERS-1: one answer per window in the same order; model_type "persistence"."""
    answers = PersistencePredictor().predict(
        [madeup_window(0, 3), madeup_window(3, 0), madeup_window(-1, 2)]
    )

    assert [answer[0].probabilities for answer in answers] == [
        (1.0, 0.0, 0.0, 0.0),
        (0.0, 0.0, 0.0, 1.0),
        (0.0, 0.0, 1.0, 0.0),
    ]
    assert PersistencePredictor.model_type == "persistence"
    assert PersistencePredictor().predict([]) == []
