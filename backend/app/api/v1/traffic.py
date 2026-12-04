"""Router for /api/v1/traffic.

Phase 3: GET /traffic/checkpoints                   the list of checkpoints.
Phase 4: GET /traffic/images/{image_id}/file        the bytes of one stored camera frame.
         GET /traffic/{checkpoint_id}/images        the newest stored frames of a checkpoint.
Phase 5: GET /traffic/current                       current traffic at every checkpoint.
         GET /traffic/{checkpoint_id}/history       5-minute traffic history of a checkpoint.
         GET /traffic/{checkpoint_id}               current traffic at one checkpoint.

The three Phase 5 endpoints return what the worker's detector stored for the
CONFIRMED camera regions. Their congestion score is a proxy from 0 to 100 and
never a waiting time; a congestion level is given only when the detector
version has provisional thresholds, and it is then marked provisional
(contract section 13).

Declaration order matters (API-2). FastAPI tries the routes in the order they
are declared, and "/{checkpoint_id}" would also catch the fixed words
"current" and "images". So the fixed paths come first: /checkpoints,
/current, /images/{image_id}/file, /{checkpoint_id}/images,
/{checkpoint_id}/history and, last, /{checkpoint_id}.

None of the six asks for an access token, and none reads the Authorization
header. The list of checkpoints is public reference data, the camera frames
are published by their source as open data, and the traffic figures are
derived from those frames. (Whether these endpoints should ask for a token is
an open question for the project owner.)

No endpoint here calls an external source, loads a model or reads an image
file to answer a traffic question. The frames were fetched and analysed
earlier by the worker; the API only reads rows from PostgreSQL (and, for the
image endpoint, the frame's file from the image folder).

As in every router: no query and no commit here. Each function hands the
request's session to app/services/traffic.py.
"""

from typing import Annotated

from fastapi import APIRouter, Path, Query, Response
from pydantic import AwareDatetime

from app.api.deps import DbSession, RequestTime, SettingsDep
from app.schemas.common import CheckpointCode, Direction, error_responses
from app.schemas.detections import ImageDetectionsResponse
from app.schemas.traffic import (
    HISTORY_DEFAULT_HOURS,
    HISTORY_MAX_HOURS,
    MAX_IMAGES_PER_CAMERA,
    CheckpointHistoryResponse,
    CheckpointImagesResponse,
    CheckpointListResponse,
    CheckpointTrafficResponse,
    TrafficCurrentResponse,
)
from app.services import detections as detections_service
from app.services import traffic as traffic_service

router = APIRouter(prefix="/traffic", tags=["traffic"])

# The largest value a BIGINT column can hold (traffic_images.id is a BIGINT).
# A larger number in the path is refused as "not valid" before any query.
_MAX_IMAGE_ID = 9_223_372_036_854_775_807

# Sent with every image answer. A stored frame never changes, so a client may
# keep it for an hour. "nosniff" tells a browser to believe the Content-Type
# and not to guess another one from the bytes.
_IMAGE_HEADERS: dict[str, str] = {
    "Cache-Control": "max-age=3600",
    "X-Content-Type-Options": "nosniff",
}


@router.get(
    "/checkpoints",
    response_model=CheckpointListResponse,
    summary="List the checkpoints",
)
def list_checkpoints(db: DbSession) -> CheckpointListResponse:
    """Return every checkpoint, ordered by id, read from the database in this request.

    A checkpoint with `has_camera_coverage` false has no camera of its own:
    every figure shown for it is inferred from `paired_checkpoint` (the
    checkpoint at the other end of the same crossing) and must be labelled as
    a lower-confidence estimate.

    In later endpoints a checkpoint is named by its `code`. The numeric `id`
    is returned for information only and is never accepted as input.
    """
    return traffic_service.list_checkpoints(db)


# Declared BEFORE "/{checkpoint_id}" (API-2): the word "current" does not match
# the checkpoint code pattern, so a later declaration would answer 422.
@router.get(
    "/current",
    response_model=TrafficCurrentResponse,
    summary="Current traffic at every checkpoint",
    responses=error_responses(503),
)
def read_current_traffic(
    db: DbSession, now: RequestTime, settings: SettingsDep
) -> TrafficCurrentResponse:
    """Return the current traffic of every checkpoint, in both directions.

    Counts come from CONFIRMED camera regions only. Each region's newest row
    of the last `max_age_seconds` is used, and a checkpoint and direction
    gets figures (`status` "ok") only when every confirmed region has one.
    Regions that are not confirmed yet are counted in `regions_unconfirmed`
    and never used.

    `congestion_score` is a proxy from 0 to 100 and never a waiting time. A
    `congestion_level` is shown only when the detector version has provisional
    thresholds, and `level_is_provisional` is then true; otherwise
    `level_unavailable_reason` says why there is none. `detector_status` and
    `detector_accuracy` say whether the detector has been evaluated.

    The Malaysian checkpoints (`has_camera_coverage` false) have no camera.
    They get no counts, only `paired_estimate`: the level of the paired
    checkpoint in the same direction, with LOW confidence.
    """
    return traffic_service.current_traffic(
        db,
        now=now,
        max_age_seconds=settings.traffic_current_max_age_seconds,
        data_source=settings.data_source_stamp,
    )


# Declared BEFORE "/{checkpoint_id}/images" so that the fixed word "images"
# at the start of a path is always read as this route.
@router.get(
    "/images/{image_id}/file",
    summary="One stored camera frame (JPEG)",
    response_class=Response,
    responses={200: {"content": {"image/jpeg": {}}}, **error_responses(404, 422, 503)},
)
def read_image_file(
    image_id: Annotated[int, Path(ge=1, le=_MAX_IMAGE_ID)],
    db: DbSession,
    settings: SettingsDep,
) -> Response:
    """Return the bytes of one stored camera frame as `image/jpeg`.

    `image_id` is the `id` of an image listed by
    `GET /traffic/{checkpoint_id}/images` (its `file_url` is this path).

    Only a frame that passed the image check and still has its file is
    served. Every other case is the same 404 `not_found`: an unknown id, a
    frame that was stored as a duplicate or as invalid, a frame whose file
    was removed, a file that is missing or too large. The client never sends
    a file path; the path comes from the database.
    """
    data = traffic_service.read_image_file(
        db,
        image_id=image_id,
        storage_root=settings.image_storage_path,
        max_bytes=settings.image_max_bytes,
    )
    return Response(content=data, media_type="image/jpeg", headers=_IMAGE_HEADERS)


@router.get(
    "/images/{image_id}/detections",
    response_model=ImageDetectionsResponse,
    summary="Vehicle boxes found in one stored frame",
    responses=error_responses(404, 422, 503),
)
def read_image_detections(
    image_id: Annotated[int, Path(ge=1, le=_MAX_IMAGE_ID)],
    db: DbSession,
) -> ImageDetectionsResponse:
    """Return the vehicle boxes the detector stored for one frame, per region.

    `image_id` is the `id` of an image listed by
    `GET /traffic/{checkpoint_id}/images`. Box and region coordinates are
    fractions of the frame (0 to 1). `analysed` is false when the frame has
    not been analysed yet or its boxes were not kept. The same 404 as the
    file endpoint covers an unknown id and a frame that may not be shown.
    """
    return detections_service.read_image_detections(db, image_id=image_id)


@router.get(
    "/{checkpoint_id}/images",
    response_model=CheckpointImagesResponse,
    summary="Latest camera frames of a checkpoint",
    responses=error_responses(404, 422, 503),
)
def list_checkpoint_images(
    checkpoint_id: Annotated[CheckpointCode, Path()],
    db: DbSession,
    now: RequestTime,
    per_camera: Annotated[int, Query(ge=1, le=MAX_IMAGES_PER_CAMERA)] = 1,
    before: Annotated[AwareDatetime | None, Query()] = None,
) -> CheckpointImagesResponse:
    """Return the newest stored frames of each active camera of one checkpoint.

    `checkpoint_id` is the checkpoint CODE (`WOODLANDS`, `TUAS`, `JB_CIQ`,
    `SECOND_LINK`). An unknown code is a 404; a malformed one is a 422.

    The answer is metadata only. Each image carries `file_url`, the path on
    this API that returns its bytes.

    `per_camera` (1 to 12, default 1) is the number of frames per camera,
    newest first. `before` (an ISO 8601 time WITH an offset) returns only
    frames captured strictly before it: to page back, send the `captured_at`
    of the oldest frame already shown.

    A checkpoint with `has_camera_coverage` false has no camera of its own.
    Its `cameras` list is empty, and `paired_checkpoint` names the checkpoint
    at the other end of the crossing. No picture is ever returned under a
    checkpoint it was not taken at.
    """
    return traffic_service.list_checkpoint_images(
        db,
        checkpoint_code=checkpoint_id,
        per_camera=per_camera,
        before=before,
        now=now,
    )


@router.get(
    "/{checkpoint_id}/history",
    response_model=CheckpointHistoryResponse,
    summary="Traffic history of a checkpoint",
    responses=error_responses(404, 422, 503),
)
def read_checkpoint_history(
    checkpoint_id: Annotated[CheckpointCode, Path()],
    db: DbSession,
    now: RequestTime,
    settings: SettingsDep,
    direction: Annotated[Direction | None, Query()] = None,
    hours: Annotated[int, Query(ge=1, le=HISTORY_MAX_HOURS)] = HISTORY_DEFAULT_HOURS,
    end: Annotated[AwareDatetime | None, Query()] = None,
) -> CheckpointHistoryResponse:
    """Return the 5-minute traffic history of one checkpoint.

    `checkpoint_id` is the checkpoint CODE; an unknown code is a 404, a
    malformed one a 422. The window is `[end - hours, end)`: `hours` is 1 to
    48 (default 6) and `end` (an ISO 8601 time WITH an offset) defaults to
    now. `direction` (SG_TO_MY or MY_TO_SG) limits the answer to one
    direction; without it both are returned.

    Counts come from the camera regions that are CONFIRMED now. Only buckets
    with at least one row are listed, oldest first; a missed interval stays
    missing. A bucket in which a confirmed region has no row is incomplete
    and has no figures.

    `congestion_score` is a proxy from 0 to 100 and never a waiting time. A
    `congestion_level` is shown only when the detector version has provisional
    thresholds, and it is then marked provisional.

    The Malaysian checkpoints have no camera: their blocks have status
    "no_camera" and no bucket. The app may ask for `paired_checkpoint` and
    must then label what it shows as the paired checkpoint's history.
    """
    return traffic_service.checkpoint_history(
        db,
        checkpoint_code=checkpoint_id,
        direction=direction,
        hours=hours,
        end=end,
        now=now,
        data_source=settings.data_source_stamp,
    )


# Declared LAST (API-2): it would otherwise also catch "/current".
@router.get(
    "/{checkpoint_id}",
    response_model=CheckpointTrafficResponse,
    summary="Current traffic at one checkpoint",
    responses=error_responses(404, 422, 503),
)
def read_checkpoint_traffic(
    checkpoint_id: Annotated[CheckpointCode, Path()],
    db: DbSession,
    now: RequestTime,
    settings: SettingsDep,
) -> CheckpointTrafficResponse:
    """Return the current traffic of one checkpoint: the same block as in /traffic/current.

    `checkpoint_id` is the checkpoint CODE (`WOODLANDS`, `TUAS`, `JB_CIQ`,
    `SECOND_LINK`); an unknown code is a 404, a malformed one a 422.

    Counts come from CONFIRMED camera regions only, and only when every
    confirmed region of the direction has a current row. `congestion_score`
    is a proxy from 0 to 100 and never a waiting time. A `congestion_level`
    is shown only when the detector version has provisional thresholds, and
    it is then marked provisional.

    The Malaysian checkpoints have no camera. They get no counts, only
    `paired_estimate`: the level of the paired checkpoint, with LOW confidence.
    """
    return traffic_service.checkpoint_traffic(
        db,
        checkpoint_code=checkpoint_id,
        now=now,
        max_age_seconds=settings.traffic_current_max_age_seconds,
        data_source=settings.data_source_stamp,
    )
