"""Which rule gave the congestion levels of an answer, and the shared notices (contract 4.6.1).

traffic_records stores a congestion score, never a class. A class is worked
out when the rows are read (database_design 4.4), by one of three rules:

  serving_forecaster     the score is recomputed with the references and class
                         thresholds of the serving forecaster, which is named;
  provisional_detector   no serving forecaster: /traffic shows a level only
                         from the provisional thresholds of the rows' own
                         detector version, marked provisional;
  no_serving_forecaster  no serving forecaster: the analytics give no level
                         and no score, counts only.

Every answer that can show a level carries a LevelRule, so the reader always
knows which rule applied.

This module is loaded by the API and imported by app.schemas.traffic, so it
imports pydantic and the standard library only (contract CV8-2).
"""

from typing import Final, Literal

from pydantic import BaseModel

LevelRuleName = Literal["serving_forecaster", "provisional_detector", "no_serving_forecaster"]
# = vocab.DATA_SOURCES (no import of schemas.traffic: it imports this module)
LevelDataSource = Literal["real", "synthetic"]
DEMO_NOTICE: Final[str] = "Demonstration data - not real traffic"
SCORE_NOTE: Final[str] = (
    "The congestion score is a proxy from 0 to 100 built from camera counts; it is never a "
    "waiting time."
)
NOTE_SERVING: Final[str] = (
    "Levels are worked out when the rows are read, from a score recomputed with the references "
    "and class thresholds of the serving forecaster {label}; the stored score is not used."
)
NOTE_PROVISIONAL: Final[str] = (
    "No serving forecaster: a level is shown only from the provisional thresholds of the rows' "
    "own detector version, and it is marked provisional."
)
NOTE_NO_SERVING: Final[str] = (
    "No serving forecaster: no congestion level or score is given; the figures are counts only."
)


class LevelRule(BaseModel):
    """Which rule gave the congestion levels of an answer (database_design 4.4)."""

    rule: LevelRuleName
    serving_model_version: str | None  # "<model_type>/<version>" of the serving row
    training_data_source: LevelDataSource | None
    note: str


def level_rule_for(
    *, label: str | None, training_data_source: str | None, provisional_fallback: bool
) -> LevelRule:
    """The LevelRule of an answer (SCH-1).

    label given: the serving forecaster's rule. Otherwise the provisional
    rule when provisional_fallback is True (the /traffic answers), else no
    level at all (the analytics).
    """
    if label is not None:
        return LevelRule(
            rule="serving_forecaster",
            serving_model_version=label,
            training_data_source=training_data_source,
            note=NOTE_SERVING.format(label=label),
        )
    if provisional_fallback:
        return LevelRule(
            rule="provisional_detector",
            serving_model_version=None,
            training_data_source=None,
            note=NOTE_PROVISIONAL,
        )
    return LevelRule(
        rule="no_serving_forecaster",
        serving_model_version=None,
        training_data_source=None,
        note=NOTE_NO_SERVING,
    )
