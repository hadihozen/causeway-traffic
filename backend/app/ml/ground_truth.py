"""Ground truth rules: which rows are labels, review moves, note codes and time helpers.

A waiting-time LABEL comes only from a person: a field timing written down by
a field surveyor, or a report sent by a user. A row is a label only when its
quality_status is "accepted" AND its source is in the allow-list
LABEL_SOURCES (ml_plan section 5, database_design 4.5). The list names what is
allowed; it is never "every source except ...". In the demonstration database
the only labels are the generated rows (source "synthetic"), and they are
never mixed with real ones.

The congestion score of the cameras is a proxy. Nothing in this module reads a
score, a congestion level, a camera row or a model output (contract GT-3), so
the automatic quality rule that uses these helpers can never judge a report by
what the camera saw.

This module is imported by the API process, so it uses the Python standard
library only (contract API6-IMPORT).

Rules: GT-1 (note texts), GT-2 (append_note), GT-3 (no camera data), GT-4
(the earliest allowed time). Every datetime given to a function here must be
timezone-aware; a naive one is a ValueError.
"""

import statistics
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from types import MappingProxyType
from typing import Final
from zoneinfo import ZoneInfo

# "Local" always means Singapore time (contract CV6-5).
SINGAPORE: Final[ZoneInfo] = ZoneInfo("Asia/Singapore")

# The label whitelist (ml_plan 5, database_design 4.5): a tuple of ALLOWED sources,
# never "all sources except ...".
LABEL_STATUS: Final[str] = "accepted"
LABEL_SOURCES: Final[tuple[str, ...]] = ("field_timing", "user_report")
DEMO_LABEL_SOURCES: Final[tuple[str, ...]] = ("synthetic",)
# The only sources the API ever writes.
API_SOURCES: Final[tuple[str, ...]] = ("field_timing", "user_report")

# Review (REV-3): from each status, the decisions an admin may make.
REVIEW_MOVES: Final[Mapping[str, frozenset[str]]] = MappingProxyType(
    {
        "pending": frozenset({"accepted", "rejected"}),
        "flagged": frozenset({"accepted", "rejected"}),
        "accepted": frozenset({"rejected"}),
        "rejected": frozenset(),
    }
)
# The closed list of reasons for which a report may be rejected (REV-7).
REJECTION_CAUSES: Final[tuple[str, ...]] = (
    "duplicate_or_resubmission",
    "impossible_overlap",
    "typing_error_confirmed",
    "test_entry",
    "burst_from_fresh_accounts",
)

# quality_notes codes (database_design 4.5 lists the first ones as examples).
NOTE_AUTO_ACCEPTED: Final[str] = "auto:accepted"
NOTE_PENDING_GUEST: Final[str] = "pending:guest"
NOTE_GENERATED: Final[str] = "generated"
NOTE_SEPARATOR: Final[str] = "; "
MAX_NOTES_LENGTH: Final[int] = 1000  # quality_notes is VARCHAR(1000)
MAX_LISTED_IDS: Final[int] = 5
# (P) starting value: no observed time (wait or count) may be earlier than
# 2026-01-01 00:00 Singapore time. It stops typed years such as 2016 or 0001 (GT-4).
FIRST_OBSERVATION_AT: Final[datetime] = datetime(2025, 12, 31, 16, 0, tzinfo=UTC)

# The account roles and the source each one writes (OBS-3).
_SOURCE_FOR_ROLE: Final[Mapping[str, str]] = MappingProxyType(
    {"field_surveyor": "field_timing", "user": "user_report", "admin": "user_report"}
)
_TWO_PLACES: Final[Decimal] = Decimal("0.01")
_MICROSECONDS_PER_MINUTE: Final[Decimal] = Decimal(60_000_000)


def _require_aware(value: datetime, name: str) -> None:
    """Raise ValueError when the datetime has no time zone."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must carry a time zone (use UTC)")


# ---------------------------------------------------------------------
# Labels and sources
# ---------------------------------------------------------------------
def label_sources_for(database_mode: str) -> tuple[str, ...]:
    """The sources whose accepted rows are labels in this database mode.

    "real" and "test" give LABEL_SOURCES; "demo" gives DEMO_LABEL_SOURCES.
    Any other word is a ValueError.
    """
    if database_mode in ("real", "test"):
        return LABEL_SOURCES
    if database_mode == "demo":
        return DEMO_LABEL_SOURCES
    raise ValueError("database_mode must be 'real', 'test' or 'demo'")


def is_label(*, quality_status: str, source: str, database_mode: str) -> bool:
    """True when a row with this status and source is a waiting-time label in this mode."""
    return quality_status == LABEL_STATUS and source in label_sources_for(database_mode)


def source_for_role(role: str) -> str:
    """The source the API writes for an account of this role (OBS-3).

    field_surveyor -> field_timing; user and admin -> user_report (a guest
    is role user). Any other role is a ValueError.
    """
    try:
        return _SOURCE_FOR_ROLE[role]
    except KeyError:
        raise ValueError("role must be 'user', 'field_surveyor' or 'admin'") from None


# ---------------------------------------------------------------------
# Waiting times and intervals
# ---------------------------------------------------------------------
def field_wait_minutes(observed_at: datetime, cleared_at: datetime) -> Decimal:
    """The wait of a field timing in minutes, rounded to 2 places (half up).

    Computed with Decimal from the exact difference (days, seconds and
    microseconds), so no binary rounding error can move the second decimal.
    ValueError when either time is naive or the clearance is before the join.
    """
    _require_aware(observed_at, "observed_at")
    _require_aware(cleared_at, "cleared_at")
    if cleared_at < observed_at:
        raise ValueError("cleared_at must not be earlier than observed_at")
    difference = cleared_at - observed_at
    microseconds = (
        difference.days * 86_400 * 1_000_000
        + difference.seconds * 1_000_000
        + difference.microseconds
    )
    minutes = Decimal(microseconds) / _MICROSECONDS_PER_MINUTE
    return minutes.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)


def interval_end(observed_at: datetime, wait_minutes: Decimal | float) -> datetime:
    """The moment a wait that started at observed_at ended: observed_at + wait."""
    return observed_at + timedelta(minutes=float(wait_minutes))


def intervals_overlap(
    a_start: datetime, a_end: datetime, b_start: datetime, b_end: datetime
) -> bool:
    """True when the two waits overlap in time (AUTO-1).

    Rows that only touch end-to-start do not overlap. Two rows with the SAME
    join time always overlap, also when one or both last 0 minutes, so a
    rejected report can never be posted again without a flag.
    """
    return (a_start < b_end and b_start < a_end) or a_start == b_start


def median_minutes(values: Sequence[Decimal | float]) -> float:
    """The median of the values as a float; ValueError for an empty sequence."""
    if len(values) == 0:
        raise ValueError("the median of no values does not exist")
    return float(statistics.median([float(value) for value in values]))


def is_far_from_median(
    wait_minutes: float, median: float, *, abs_minutes: float, rel_fraction: float
) -> bool:
    """True when the wait differs from the median by MORE than the larger of the two limits."""
    return abs(wait_minutes - median) > max(abs_minutes, rel_fraction * median)


# ---------------------------------------------------------------------
# Singapore days
# ---------------------------------------------------------------------
def singapore_date(at: datetime) -> date:
    """The Singapore calendar date of this moment."""
    _require_aware(at, "at")
    return at.astimezone(SINGAPORE).date()


def singapore_day_bounds(at: datetime) -> tuple[datetime, datetime]:
    """UTC start (inclusive) and end (exclusive) of the Singapore day that contains at."""
    local_day = singapore_date(at)
    start_local = datetime(local_day.year, local_day.month, local_day.day, tzinfo=SINGAPORE)
    next_day = local_day + timedelta(days=1)
    end_local = datetime(next_day.year, next_day.month, next_day.day, tzinfo=SINGAPORE)
    return start_local.astimezone(UTC), end_local.astimezone(UTC)


# ---------------------------------------------------------------------
# Review
# ---------------------------------------------------------------------
def review_move_allowed(current_status: str, decision: str) -> bool:
    """True when an admin may move a report from current_status to decision (REV-3)."""
    return decision in REVIEW_MOVES.get(current_status, frozenset())


# ---------------------------------------------------------------------
# quality_notes texts (GT-1, GT-2)
# ---------------------------------------------------------------------
def _id_list(ids: Sequence[int]) -> str:
    """Ids sorted ascending, at most MAX_LISTED_IDS of them, then ",..." when cut."""
    ordered = sorted(int(item) for item in ids)
    text = ",".join(str(item) for item in ordered[:MAX_LISTED_IDS])
    if len(ordered) > MAX_LISTED_IDS:
        text += ",..."
    return text


def overlap_note(ids: Sequence[int]) -> str:
    """For example "flag:overlap(id=12,15)"."""
    return f"flag:overlap(id={_id_list(ids)})"


def resubmission_note(ids: Sequence[int]) -> str:
    """For example "flag:resubmission(id=7)"."""
    return f"flag:resubmission(id={_id_list(ids)})"


def median_note(neighbours: int, median: float) -> str:
    """For example "flag:median(n=3,median=14.00)"."""
    return f"flag:median(n={int(neighbours)},median={median:.2f})"


def review_note(decision: str, cause: str | None, note: str) -> str:
    """For example "review:accepted: checked" or "review:rejected:test_entry: line 4"."""
    if cause is None:
        return f"review:{decision}: {note}"
    return f"review:{decision}:{cause}: {note}"


def append_note(existing: str | None, addition: str) -> str:
    """Add a note after the existing codes, separated by "; " (GT-2).

    When the result would be longer than MAX_NOTES_LENGTH, the ADDITION is cut
    at its end; the existing codes are never cut.
    """
    if existing is None:
        return addition[:MAX_NOTES_LENGTH]
    combined = existing + NOTE_SEPARATOR + addition
    if len(combined) <= MAX_NOTES_LENGTH:
        return combined
    room = MAX_NOTES_LENGTH - len(existing) - len(NOTE_SEPARATOR)
    if room <= 0:
        # No room left for even one character of the addition: the stored
        # codes stay as they are.
        return existing
    return existing + NOTE_SEPARATOR + addition[:room]
