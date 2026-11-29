"""Request and response schemas of the observation endpoints (Phase 6, contract section 4.7).

Two kinds of ground truth are sent by people:
- a waiting time (POST /observations): a field timing by a field_surveyor
  (join and clearance times) or a report by any other account (join time and
  minutes waited);
- a throughput count (POST /observations/throughput): vehicles counted by a
  field_surveyor over a known period.

No request schema has a source, quality_status, quality_notes, user_id or
reviewed_at field, and every request schema refuses unknown keys, so a client
can never choose its own source or status (SCH6-2). The source comes from the
account's role on the server.

A reporter never sees quality_notes: ObservationResponse has no such field.
The admin's views (AdminObservationResponse, ReviewQueueItem) carry it
(SCH6-3). Every datetime of a response is written in UTC (SCH6-1).
"""

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Final, Literal

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

from app.schemas.common import CheckpointCode, Direction, Role

# ---------------------------------------------------------------------
# Vocabulary types. Each list equals the tuple named in the comment.
# ---------------------------------------------------------------------
WaitTravelMode = Literal["car", "motorcycle", "bus", "other"]  # vocab.WAIT_TRAVEL_MODES
ThroughputTravelMode = Literal["car", "motorcycle", "bus", "mixed"]  # vocab.THROUGHPUT_TRAVEL_MODES
WaitSource = Literal["field_timing", "user_report", "synthetic"]  # vocab.WAIT_SOURCES
QualityStatus = Literal["pending", "accepted", "flagged", "rejected"]  # vocab.QUALITY_STATUSES
ReviewDecision = Literal["accepted", "rejected"]
RejectionCause = Literal[
    "duplicate_or_resubmission",
    "impossible_overlap",
    "typing_error_confirmed",
    "test_entry",
    "burst_from_fresh_accounts",
]
# equal to ground_truth.REJECTION_CAUSES (a test compares them)

# ---------------------------------------------------------------------
# Limits of the list endpoints and of the request values
# ---------------------------------------------------------------------
MY_REPORTS_DEFAULT_LIMIT: Final[int] = 50
MY_REPORTS_MAX_LIMIT: Final[int] = 100
REVIEW_QUEUE_DEFAULT_LIMIT: Final[int] = 100
REVIEW_QUEUE_MAX_LIMIT: Final[int] = 200
THROUGHPUT_DEFAULT_LIMIT: Final[int] = 100
THROUGHPUT_MAX_LIMIT: Final[int] = 200
MAX_VEHICLES_COUNTED: Final[int] = 100_000
MAX_LANES_OPEN: Final[int] = 50
REVIEW_NOTE_MAX_LENGTH: Final[int] = 300

# The admin's review note: stripped, 1 to 300 characters, no control character
# (PostgreSQL text cannot hold NUL, and a note is shown in lists).
ReviewNote = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=REVIEW_NOTE_MAX_LENGTH,
        pattern=r"^[^\x00-\x1f\x7f]+$",
    ),
]


def _to_utc(value: datetime) -> datetime:
    """An aware datetime moved to UTC; a naive one is taken as UTC already."""
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


# A datetime of a RESPONSE: always written in UTC (SCH6-1).
UtcDatetime = Annotated[datetime, AfterValidator(_to_utc)]


# ---------------------------------------------------------------------
# Waiting times
# ---------------------------------------------------------------------
class ObservationCreate(BaseModel):
    """Body of POST /observations. Which of the two last fields is needed depends on the role."""

    model_config = ConfigDict(extra="forbid")

    checkpoint: CheckpointCode  # a locations.code, for example "WOODLANDS"
    direction: Direction
    travel_mode: WaitTravelMode
    observed_at: AwareDatetime  # the moment the vehicle joined the queue
    cleared_at: AwareDatetime | None = None  # field timings only
    wait_minutes: Decimal | None = Field(
        default=None, ge=0, le=600, max_digits=5, decimal_places=2, allow_inf_nan=False
    )  # user reports only


class ObservationResponse(BaseModel):
    """One stored waiting time as its REPORTER sees it: no quality_notes (SCH6-3)."""

    id: int
    checkpoint: str
    direction: Direction
    travel_mode: WaitTravelMode
    observed_at: UtcDatetime
    cleared_at: UtcDatetime | None
    wait_minutes: float
    source: WaitSource
    quality_status: QualityStatus
    reviewed_at: UtcDatetime | None
    created_at: UtcDatetime


class AdminObservationResponse(ObservationResponse):
    """One stored waiting time as the ADMIN sees it, with the quality notes."""

    quality_notes: str | None  # the codes of GT-1 and the review notes


class MyReportsResponse(BaseModel):
    """Answer of GET /observations/my-reports."""

    items: list[ObservationResponse]  # newest first (id descending)
    next_before_id: int | None  # pass as before_id for the next page; None at the end


class ReviewQueueItem(AdminObservationResponse):
    """One report waiting for review, with what the admin needs to know about its account."""

    user_id: uuid.UUID | None
    reporter_is_guest: bool | None  # None when the account was deleted
    reporter_role: Role | None
    reporter_created_at: UtcDatetime | None  # account age, for the "fresh accounts" cause


class ReviewQueueResponse(BaseModel):
    """Answer of GET /observations/review-queue."""

    items: list[ReviewQueueItem]  # oldest first (id ascending)
    next_after_id: int | None


class ReviewRequest(BaseModel):
    """Body of PATCH /observations/{id}/review."""

    model_config = ConfigDict(extra="forbid")

    decision: ReviewDecision
    cause: RejectionCause | None = None  # required for "rejected", refused for "accepted"
    note: ReviewNote


# ---------------------------------------------------------------------
# Throughput counts
# ---------------------------------------------------------------------
class ThroughputCreate(BaseModel):
    """Body of POST /observations/throughput."""

    model_config = ConfigDict(extra="forbid")

    checkpoint: CheckpointCode
    direction: Direction
    travel_mode: ThroughputTravelMode
    observed_at: AwareDatetime  # START of the counting period
    period_seconds: int = Field(ge=1, le=3600)
    vehicles_counted: int = Field(ge=0, le=MAX_VEHICLES_COUNTED)
    lanes_open: int | None = Field(default=None, ge=1, le=MAX_LANES_OPEN)


class ThroughputResponse(BaseModel):
    """One stored throughput count."""

    id: int
    checkpoint: str
    direction: Direction
    travel_mode: ThroughputTravelMode
    observed_at: UtcDatetime
    period_seconds: int
    period_ends_at: UtcDatetime
    vehicles_counted: int
    lanes_open: int | None
    source: Literal["field_count"]
    created_at: UtcDatetime


class ThroughputListResponse(BaseModel):
    """Answer of GET /observations/throughput."""

    items: list[ThroughputResponse]  # newest first (id descending)
    next_before_id: int | None
