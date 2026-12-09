"""Joins the ten routers of version 1 under the fixed prefix /api/v1.

The prefix is a fixed name of the project (docs/architecture.md, 5.1): the
Flutter app builds every address from it.

The order of the include_router calls is the order of the paths in the
OpenAPI document. The two journey routers (journey.py and
journey_analytics.py, both with the prefix /journey and the tag "journey")
come after the planner and before the analytics: a test requires the seven
analytics paths to be the last paths of the document.
"""

from typing import Final

from fastapi import APIRouter

from app.api.v1 import (
    analytics,
    auth,
    health,
    journey,
    journey_analytics,
    observations,
    planner,
    predictions,
    traffic,
    users,
)

API_V1_PREFIX: Final[str] = "/api/v1"

api_router = APIRouter(prefix=API_V1_PREFIX)
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(traffic.router)
api_router.include_router(observations.router)
api_router.include_router(predictions.router)
api_router.include_router(planner.router)
api_router.include_router(journey.router)
api_router.include_router(journey_analytics.router)
api_router.include_router(analytics.router)
