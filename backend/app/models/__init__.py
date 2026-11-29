"""SQLAlchemy models: the 19 tables of docs/database_design.md.

Importing this package imports all six model modules, so the shared MetaData
("Base.metadata") knows every table before Alembic or a test uses it. A table
whose module was never imported would be missing from the migration
comparison and from foreign-key resolution.

Code elsewhere imports the classes from here, for example
"from app.models import User, Location".

Table to class to module (docs/database_design.md, section 10.1):
  identity.py      users, user_preferences, notification_settings,
                   refresh_tokens, travel_plans
  reference.py     locations, cameras, camera_regions, holiday_records,
                   school_holiday_periods
  registry.py      model_versions, historical_patterns
  collected.py     api_collection_logs, traffic_images, traffic_records,
                   weather_records
  ground_truth.py  wait_observations, throughput_observations
  outputs.py       prediction_results
"""

from app.database.base import Base
from app.models.collected import ApiCollectionLog, TrafficImage, TrafficRecord, WeatherRecord
from app.models.ground_truth import ThroughputObservation, WaitObservation
from app.models.identity import (
    NotificationSetting,
    RefreshToken,
    TravelPlan,
    User,
    UserPreference,
)
from app.models.outputs import PredictionResult
from app.models.reference import (
    Camera,
    CameraRegion,
    HolidayRecord,
    Location,
    SchoolHolidayPeriod,
)
from app.models.registry import HistoricalPattern, ModelVersion

__all__ = [
    "ApiCollectionLog",
    "Base",
    "Camera",
    "CameraRegion",
    "HistoricalPattern",
    "HolidayRecord",
    "Location",
    "ModelVersion",
    "NotificationSetting",
    "PredictionResult",
    "RefreshToken",
    "SchoolHolidayPeriod",
    "ThroughputObservation",
    "TrafficImage",
    "TrafficRecord",
    "TravelPlan",
    "User",
    "UserPreference",
    "WaitObservation",
    "WeatherRecord",
]
