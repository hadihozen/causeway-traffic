"""The day-type rule shared by training, the worker and the API (contract 4.3).

database_design 12.3 asks for ONE function, free of PyTorch, that every part
uses to put a date into one of the four day types of the historical patterns:

  PUBLIC_HOLIDAY  a Singapore public holiday, or a Malaysian holiday that
                  Johor observes (the first match wins, so a Sunday that is a
                  holiday is a PUBLIC_HOLIDAY)
  SATURDAY, SUNDAY
  WORKING_DAY     every other day

A date whose year has no holiday rows loaded for Singapore or for Malaysia
cannot be classified: we do not know whether it is a holiday, so the answer
is None ("unclassifiable") and never a guess.

This module uses the Python standard library only, so the API may import it.
Rules: DT-1 and DT-2 of the Phase 7 contract.
"""

from datetime import date, datetime
from typing import Final
from zoneinfo import ZoneInfo

DAY_TYPES: Final[tuple[str, ...]] = (
    "WORKING_DAY",
    "SATURDAY",
    "SUNDAY",
    "PUBLIC_HOLIDAY",
)  # = vocab.DAY_TYPES
DAY_TYPE_RULE: Final[str] = (
    "database_design 4.3, first match wins: PUBLIC_HOLIDAY (Singapore, or a Malaysian "
    "holiday that Johor observes), SATURDAY, SUNDAY, WORKING_DAY; a date whose year has no "
    "Singapore or no Malaysian holiday row is unclassifiable"
)
# The same zone as app.ml.ground_truth.SINGAPORE (a test compares the results).
_SINGAPORE: Final[ZoneInfo] = ZoneInfo("Asia/Singapore")
_SATURDAY: Final[int] = 5  # date.weekday(): Monday 0 ... Sunday 6
_SUNDAY: Final[int] = 6


def _require_aware(value: datetime, name: str) -> None:
    """Raise ValueError when the value is not an aware datetime."""
    if not isinstance(value, datetime):
        raise ValueError(f"{name} must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must carry a time zone (use UTC)")


def day_type(
    local_date: date, *, sg_public_holiday: bool | None, my_public_holiday: bool | None
) -> str | None:
    """The day type of a Singapore date, or None when it cannot be classified (DT-1).

    sg_public_holiday: is_public_holiday_sg of the bucket table.
    my_public_holiday: is_public_holiday_johor (every stored Malaysian row is
    Johor's calendar). None for either flag means "the holiday year is not
    loaded", and the answer is then None.
    """
    if not isinstance(local_date, date):
        raise ValueError("local_date must be a date")
    if sg_public_holiday is None or my_public_holiday is None:
        return None
    if sg_public_holiday or my_public_holiday:
        return "PUBLIC_HOLIDAY"
    weekday = local_date.weekday()
    if weekday == _SATURDAY:
        return "SATURDAY"
    if weekday == _SUNDAY:
        return "SUNDAY"
    return "WORKING_DAY"


def local_hour(at: datetime) -> int:
    """The Singapore hour 0 to 23 of an aware moment (DT-2)."""
    _require_aware(at, "at")
    return at.astimezone(_SINGAPORE).hour


def local_date(at: datetime) -> date:
    """The Singapore calendar date of an aware moment (DT-2)."""
    _require_aware(at, "at")
    return at.astimezone(_SINGAPORE).date()
