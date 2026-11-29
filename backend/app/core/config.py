"""Application settings, read once from environment variables and the ".env" file.

Every process (API, worker, Alembic, tests, ML scripts) gets its configuration
from here and from nowhere else. The variable names are defined in
".env.example" at the project root; each one becomes a lower-case field of
"Settings" (APP_ENV becomes app_env, and so on).

Where a value comes from, highest priority first:
  1. a real environment variable of the process (this is how the tests force
     APP_ENV=test and how the demonstration launcher sets DEMO_MODE=true),
  2. the ".env" file at the project root,
  3. the default written in this file, which equals the ".env.example" value.

Secrets are never shown: the JWT secret and the API keys are "SecretStr"
values, the database URLs are left out of repr(), and validation errors do not
echo the rejected input. Do not log "settings.model_dump()"; to show which
database is in use, log "settings.safe_active_database_url".

Status: written without being run. The Phase 2 tests are its first check.
"""

import os
import re
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Final, Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, ValidationInfo, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

# This file is backend/app/core/config.py, so the project root is three folders
# above the folder it sits in. Working from the file's own location (instead of
# the current directory) means ".env" is found whether a command is started
# from the project root, from backend/ or by an IDE.
PROJECT_ROOT: Path = Path(__file__).resolve().parents[3]
ENV_FILE: Path = PROJECT_ROOT / ".env"

# The three fixed database names (docs/architecture.md, section 5.1). They are
# constants, not settings, so that a typing mistake in ".env" can never make
# the tests or the demonstration mode write into the database of real data.
DEV_DATABASE_NAME: str = "causeway_traffic"
TEST_DATABASE_NAME: str = "causeway_traffic_test"
DEMO_DATABASE_NAME: str = "causeway_traffic_demo"

# Text that every placeholder in ".env.example" contains.
PLACEHOLDER_MARKER: str = "change-me"

AppEnv = Literal["development", "test", "production"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR"]
TrafficImageSource = Literal["datagovsg", "lta_datamall"]
DatabaseMode = Literal["test", "demo", "real"]
NagerApiVersion = Literal["both", "v3", "v4"]

# What HTTP_USER_AGENT may look like: a plain client name such as
# "traffic-collector/0.1". Letters, digits, ".", "_", "/", "-" and spaces only,
# at most 100 characters. No "@" and no ":", so an e-mail address or a URL
# (which would identify a person or a place) cannot be put there by mistake.
_USER_AGENT_PATTERN: Final[re.Pattern[str]] = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/ -]{0,99}")

# What one entry of IMAGE_DOWNLOAD_HOSTS may look like: a plain host name with
# at least one dot, for example "images.data.gov.sg". No scheme ("https://"),
# no port (":443"), no path and no "*".
_HOST_NAME_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+"
)


# The values LABEL_POOL_EVERY_HOURS may take: the whole numbers that divide 24,
# so that the label-pool slots fall at the same hours every day (Phase 5).
LABEL_POOL_EVERY_HOURS_CHOICES: Final[tuple[int, ...]] = (1, 2, 3, 4, 6, 8, 12, 24)
# Phase 7: a 5-minute bucket is the one to forecast for this long (CYC-2).
FORECAST_WINDOW_SECONDS: Final[int] = 300


def database_name_from_url(url: str) -> str | None:
    """Return the database name inside a SQLAlchemy URL.

    Raises ValueError when the text is not a URL. The message never contains
    the URL itself, because the URL holds the database password.
    """
    try:
        return make_url(url).database
    except (ArgumentError, ValueError):
        # ArgumentError: not a URL at all. ValueError: for example a port that
        # is not a number. "from None" drops the original error, so no piece
        # of the URL can leak through it.
        raise ValueError(
            "the value is not a valid SQLAlchemy database URL; expected the form "
            "postgresql+psycopg://user:password@host:port/dbname"
        ) from None


def safe_database_url(url: str) -> str:
    """Return a database URL with its password replaced by "***", safe to log or print."""
    try:
        return make_url(url).render_as_string(hide_password=True)
    except (ArgumentError, ValueError):
        return "<database URL that could not be parsed>"


def _is_same_or_nested(first: Path, second: Path) -> bool:
    """Return True when the two folders are the same or one lies inside the other."""
    # normcase makes the comparison ignore letter case on Windows, where
    # "ML\Models" and "ml\models" are the same folder.
    a = Path(os.path.normcase(first.resolve()))
    b = Path(os.path.normcase(second.resolve()))
    return a == b or a in b.parents or b in a.parents


def _is_https_origin(origin: str) -> bool:
    """True when the text is one https origin: "https://host" or "https://host:port".

    One "/" at the end is allowed. Refused: any other scheme, a "*" anywhere,
    a missing host, a user name or password, a path, a query and a fragment.
    """
    if "*" in origin or "?" in origin or "#" in origin:
        return False
    try:
        parts = urlsplit(origin)
        # Reading .port raises ValueError for a port that is not a number.
        _ = parts.port
    except ValueError:
        return False
    return (
        parts.scheme == "https"
        and bool(parts.hostname)
        and parts.username is None
        and parts.password is None
        and parts.path in ("", "/")
        and not parts.query
        and not parts.fragment
    )


class Settings(BaseSettings):
    """All configuration of the backend. Create it through get_settings()."""

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        # ".env" also holds the POSTGRES_* and PGADMIN_* values that only Docker
        # Compose reads. "ignore" lets them be there without an error.
        extra="ignore",
        case_sensitive=False,
        # A line such as "API_PORT=" (nothing after "=") counts as "not set", so
        # the default below applies instead of a confusing conversion error.
        env_ignore_empty=True,
        # A validation error normally prints the rejected input. Here the input
        # may be a secret or a URL with a password, so it is not printed.
        hide_input_in_errors=True,
        # Older pydantic releases warned about any field starting with
        # "model_". The field model_dir is named after its variable in
        # ".env.example" and has to keep that name, so only the prefixes of
        # methods that really exist on the base classes are protected.
        protected_namespaces=("model_validate", "model_dump", "settings_"),
    )

    # --- Application -------------------------------------------------
    app_env: AppEnv = "development"
    log_level: LogLevel = "INFO"
    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8000, ge=1, le=65535)
    # Kept as the raw comma-separated text of the file. pydantic-settings would
    # try to read a list-typed field as JSON; use cors_allowed_origins_list.
    cors_allowed_origins: str = ""

    # --- Database ----------------------------------------------------
    # The defaults are the placeholders of ".env.example" ("change-me" is not a
    # real password). repr=False keeps the URLs out of repr(settings).
    database_url: str = Field(
        default="postgresql+psycopg://causeway:change-me@127.0.0.1:5432/causeway_traffic",
        repr=False,
    )
    test_database_url: str = Field(
        default="postgresql+psycopg://causeway:change-me@127.0.0.1:5432/causeway_traffic_test",
        repr=False,
    )
    demo_database_url: str = Field(
        default="postgresql+psycopg://causeway:change-me@127.0.0.1:5432/causeway_traffic_demo",
        repr=False,
    )

    # --- Security ----------------------------------------------------
    # The default is the placeholder of ".env.example". It is accepted only in
    # development and test (see the checks at the end of this class).
    jwt_secret_key: SecretStr = SecretStr("change-me-generate-a-random-secret-of-at-least-32-bytes")
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = Field(default=30, ge=1)
    refresh_token_expire_days: int = Field(default=60, ge=1)

    # --- External APIs -----------------------------------------------
    # Empty means "no key yet". Read a key with .get_secret_value().
    lta_account_key: SecretStr = SecretStr("")
    data_gov_sg_api_key: SecretStr = SecretStr("")
    traffic_image_source: TrafficImageSource = "datagovsg"

    # --- Collection (worker, Phase 4) --------------------------------
    collection_interval_seconds: int = Field(default=60, ge=1)
    weather_interval_seconds: int = Field(default=900, ge=1)
    holiday_sync_hour_utc: int = Field(default=18, ge=0, le=23)
    http_timeout_seconds: int = Field(default=20, ge=1)
    http_max_retries: int = Field(default=3, ge=0)
    # The User-Agent header sent to every external source: a generic client
    # name, never a person, an e-mail address, a university or a PC name.
    http_user_agent: str = "traffic-collector/0.1"
    nager_api_version: NagerApiVersion = "both"
    # Kept as the raw comma-separated text, like cors_allowed_origins; use
    # image_download_hosts_list.
    image_download_hosts: str = "images.data.gov.sg"
    image_max_bytes: int = Field(default=5_000_000, ge=1024, le=50_000_000)
    # The upper bound is the limit the Pillow image library itself uses.
    image_max_pixels: int = Field(default=8_294_400, ge=1, le=89_478_485)
    backfill_start_date: date = date(2024, 1, 1)
    backfill_pause_seconds: float = Field(default=5.0, ge=2.0, le=300.0)

    # --- External API health (API, Phase 4) --------------------------
    health_images_stale_seconds: int = Field(default=900, ge=1)
    health_weather_stale_seconds: int = Field(default=2700, ge=1)
    health_holidays_stale_seconds: int = Field(default=259200, ge=1)

    # --- Observation quality checks (API, Phase 6) -------------------
    obs_user_report_max_age_hours: int = Field(default=24, ge=1)
    obs_max_reports_per_day: int = Field(default=6, ge=1)
    obs_clock_skew_seconds: int = Field(default=120, ge=0)
    obs_consistency_window_minutes: int = Field(default=30, ge=1)
    obs_consistency_min_neighbours: int = Field(default=2, ge=1)
    obs_consistency_abs_minutes: int = Field(default=20, ge=0)
    obs_consistency_rel_fraction: float = Field(default=0.5, ge=0)
    # Phase 6: the two observation endpoints stay closed until the owner opens
    # them (decision 9), and the last day on which a review may be made (the
    # label freeze; None means "no freeze yet").
    obs_entry_enabled: bool = False
    obs_label_freeze_date: date | None = None

    # --- Little's Law estimate (dataset builder, Phase 6) ------------
    littles_law_recency_minutes: int = Field(default=30, ge=1)
    throughput_min_period_seconds: int = Field(default=300, ge=1)
    # Phase 6: the queue window (minutes of camera buckets whose mean count is
    # L) and the largest change of the count inside it. Starting values.
    littles_law_queue_window_minutes: int = Field(default=15, ge=5, le=120)
    littles_law_max_change_fraction: float = Field(default=0.5, gt=0, le=10)

    # --- Storage and models ------------------------------------------
    # Folders as written in ".env" (relative to the project root). Code uses the
    # resolved properties image_storage_path, model_path and demo_model_path.
    image_storage_dir: str = "backend/storage/images"
    image_retention_hours: int = Field(default=72, ge=1)
    model_dir: str = "ml/models"
    demo_model_dir: str = "ml/data/synthetic/models"

    # --- Computer vision (worker, ML tools, API; Phase 5) ---
    # Every number here is a starting value, a convention and not a finding.
    # The detector's own settings (weights, input size, thresholds) are NOT
    # here: they belong to a registered detector version (contract SET-2).
    detection_enabled: bool = False
    detection_interval_seconds: int = Field(default=60, ge=10, le=3600)
    detector_threads: int = Field(default=12, ge=1, le=64)
    # Folders as written in ".env" (relative to the project root). Code uses
    # the resolved properties ultralytics_config_path and label_pool_path.
    ultralytics_config_dir: str = "ml/data/interim/ultralytics"
    label_pool_enabled: bool = True
    label_pool_dir: str = "ml/data/raw/label_pool"
    label_pool_max_mb: int = Field(default=2000, ge=10, le=1_000_000)
    label_pool_every_hours: int = 1
    label_page_port: int = Field(default=8765, ge=1024, le=65535)
    traffic_current_max_age_seconds: int = Field(default=900, ge=60, le=86400)

    # --- Modes -------------------------------------------------------
    demo_mode: bool = False

    # --- Forecasting (worker, ML scripts and API; Phase 7) ---
    # Every number here is a starting value, a convention and not a finding.
    # The model settings themselves (trees, layers, thresholds, calibration)
    # are not here: they belong to a registered model version (contract SET7-2).
    # These fields come after demo_mode on purpose: nothing may be added between
    # demo_model_dir and demo_mode (contract SET7-3).
    forecast_enabled: bool = False
    # A bucket stays the one to forecast for 300 s; the interval plus the settle time must
    # fit in it, or anchors are skipped or never reach the waiting deadline (checked below).
    forecast_interval_seconds: int = Field(default=60, ge=10, le=180)
    forecast_settle_seconds: int = Field(default=120, ge=0, le=240)
    forecast_threads: int = Field(default=2, ge=1, le=16)
    training_threads: int = Field(default=4, ge=1, le=16)
    predictions_max_age_seconds: int = Field(default=900, ge=60, le=86400)

    # --- Tidying the input -------------------------------------------
    @field_validator("app_env", "traffic_image_source", "nager_api_version", mode="before")
    @classmethod
    def _strip_and_lower(cls, value: object) -> object:
        """Accept "Development" or " test " as well as the exact lower-case value."""
        if isinstance(value, str):
            return value.strip().lower()
        return value

    @field_validator("log_level", mode="before")
    @classmethod
    def _strip_and_upper(cls, value: object) -> object:
        """Accept "info" as well as "INFO"."""
        if isinstance(value, str):
            return value.strip().upper()
        return value

    # --- Rules for one value (Phase 4) -------------------------------
    # Both messages name the VARIABLE and never repeat the refused value.
    @field_validator("http_user_agent", mode="after")
    @classmethod
    def _check_user_agent(cls, value: str) -> str:
        """Strip the text and refuse anything that is not a plain client name."""
        value = value.strip()
        if _USER_AGENT_PATTERN.fullmatch(value) is None:
            raise ValueError(
                "HTTP_USER_AGENT must be a plain client name such as traffic-collector/0.1: "
                "1 to 100 characters, starting with a letter or a digit, using only letters, "
                'digits, ".", "_", "/", "-" and spaces (so no e-mail address and no URL)'
            )
        return value

    @field_validator("image_download_hosts", mode="after")
    @classmethod
    def _check_image_download_hosts(cls, value: str) -> str:
        """Refuse a list that is empty or holds anything but plain host names."""
        hosts = [item.strip().lower() for item in value.split(",") if item.strip()]
        if not hosts:
            raise ValueError("IMAGE_DOWNLOAD_HOSTS must name at least one host")
        for host in hosts:
            if _HOST_NAME_PATTERN.fullmatch(host) is None:
                raise ValueError(
                    "IMAGE_DOWNLOAD_HOSTS must be plain host names separated by commas, each "
                    'with at least one dot: no "https://", no port, no path and no "*"'
                )
        return value

    # --- Rules for one value (Phase 5) -------------------------------
    # The messages name the VARIABLE and never repeat the refused value (SET-4).
    @field_validator("ultralytics_config_dir", "label_pool_dir", mode="after")
    @classmethod
    def _check_folder_name(cls, value: str, info: ValidationInfo) -> str:
        """Strip the text and refuse an empty folder name."""
        value = value.strip()
        if not value:
            raise ValueError(f"{str(info.field_name).upper()} must name a folder")
        return value

    @field_validator("label_pool_every_hours", mode="after")
    @classmethod
    def _check_label_pool_every_hours(cls, value: int) -> int:
        """Accept only a number of hours that divides the day into equal slots."""
        if value not in LABEL_POOL_EVERY_HOURS_CHOICES:
            raise ValueError("LABEL_POOL_EVERY_HOURS must divide 24: 1, 2, 3, 4, 6, 8, 12 or 24")
        return value

    # --- Rules that involve more than one value ----------------------
    @model_validator(mode="after")
    def _check_consistency(self) -> Self:
        """Refuse combinations that would mix real and synthetic data or weaken security."""
        if self.demo_mode and self.app_env == "production":
            raise ValueError(
                "DEMO_MODE=true is refused when APP_ENV=production: the demonstration "
                "mode uses synthetic data and exists only on the development PC"
            )

        # The placeholder is long enough to pass a length check, so it is
        # refused by its content wherever real users could be affected.
        secret = self.jwt_secret_key.get_secret_value()
        if self.app_env not in ("development", "test") and PLACEHOLDER_MARKER in secret:
            raise ValueError(
                f"JWT_SECRET_KEY still contains the placeholder '{PLACEHOLDER_MARKER}'. "
                "Generate a random secret (see .env.example) before running with "
                f"APP_ENV={self.app_env}"
            )

        # docs/architecture.md, section 5.1: DEMO_DATABASE_URL must name exactly
        # the demonstration database, and the other two URLs must not name it.
        names: dict[str, str | None] = {}
        for variable, url in (
            ("DATABASE_URL", self.database_url),
            ("TEST_DATABASE_URL", self.test_database_url),
            ("DEMO_DATABASE_URL", self.demo_database_url),
        ):
            try:
                names[variable] = database_name_from_url(url)
            except ValueError as error:
                raise ValueError(f"{variable}: {error}") from None
        if names["DEMO_DATABASE_URL"] != DEMO_DATABASE_NAME:
            raise ValueError(
                f"DEMO_DATABASE_URL must name the database '{DEMO_DATABASE_NAME}' exactly"
            )
        for variable in ("DATABASE_URL", "TEST_DATABASE_URL"):
            if names[variable] == DEMO_DATABASE_NAME:
                raise ValueError(
                    f"{variable} must not name the demonstration database '{DEMO_DATABASE_NAME}'"
                )

        # .env.example: the folder of synthetic model files must be kept apart
        # from the folder of real ones, so that a model trained on generated
        # data can never be loaded as a real one.
        if _is_same_or_nested(self.model_path, self.demo_model_path):
            raise ValueError(
                "DEMO_MODEL_DIR must not be the same folder as MODEL_DIR, inside it or around it"
            )

        # Phase 7 (CYC-2, JOB-5): one bucket is the one to forecast for 300 seconds, and
        # the waiting deadline leaves 300 - FORECAST_SETTLE_SECONDS of them. A run must
        # fall inside that part, so the two settings together must fit in 300 seconds.
        if self.forecast_interval_seconds + self.forecast_settle_seconds > FORECAST_WINDOW_SECONDS:
            raise ValueError(
                "FORECAST_INTERVAL_SECONDS plus FORECAST_SETTLE_SECONDS must be at most "
                f"{FORECAST_WINDOW_SECONDS} (one 5-minute bucket); otherwise buckets are "
                "skipped or never forecast"
            )
        return self

    @model_validator(mode="after")
    def _check_computer_vision(self) -> Self:
        """Refuse a label pool inside the image folder and a labelling port equal to the API's."""
        # Retention deletes files under IMAGE_STORAGE_DIR. The label pool must
        # live elsewhere, so that a frame copied for labelling is never deleted.
        if _is_same_or_nested(self.label_pool_path, self.image_storage_path):
            raise ValueError(
                "LABEL_POOL_DIR must not be the same folder as IMAGE_STORAGE_DIR, "
                "inside it or around it"
            )
        if self.label_page_port == self.api_port:
            raise ValueError("LABEL_PAGE_PORT must differ from API_PORT")
        return self

    @model_validator(mode="after")
    def _check_production(self) -> Self:
        """Phase 12 (P-1): in production, CORS_ALLOWED_ORIGINS lists https origins only.

        An empty setting stays allowed: it means "CORS off", which is what the
        Android app needs (it is not a browser). The rules on DATABASE_URL are
        NOT here: they run at start-up (app/core/production_checks.py), because
        many tests build production settings with the default URL.
        """
        if self.app_env != "production":
            return self
        for origin in self.cors_allowed_origins_list:
            if not _is_https_origin(origin):
                raise ValueError(
                    "CORS_ALLOWED_ORIGINS must list https origins only when "
                    'APP_ENV=production; "*" is refused'
                )
        return self

    # --- Derived values ----------------------------------------------
    @property
    def database_mode(self) -> DatabaseMode:
        """The one derived mode value: "test", "demo" or "real".

        APP_ENV=test wins over DEMO_MODE, so a test run can never reach the
        demonstration or the real database (docs/database_design.md, 12.3).
        """
        if self.app_env == "test":
            return "test"
        if self.demo_mode:
            return "demo"
        return "real"

    @property
    def active_database_url(self) -> str:
        """The URL this process must connect to, chosen by database_mode.

        It contains the password. Pass it to SQLAlchemy; never print it.
        """
        mode = self.database_mode
        if mode == "test":
            return self.test_database_url
        if mode == "demo":
            return self.demo_database_url
        return self.database_url

    @property
    def safe_active_database_url(self) -> str:
        """The active database URL with the password hidden, for log lines and messages."""
        return safe_database_url(self.active_database_url)

    @property
    def cors_allowed_origins_list(self) -> list[str]:
        """CORS_ALLOWED_ORIGINS split at the commas; an empty setting gives an empty list."""
        return [item.strip() for item in self.cors_allowed_origins.split(",") if item.strip()]

    @property
    def image_download_hosts_list(self) -> list[str]:
        """IMAGE_DOWNLOAD_HOSTS split at the commas, stripped and lower-cased."""
        return [
            item.strip().lower() for item in self.image_download_hosts.split(",") if item.strip()
        ]

    @property
    def image_storage_path(self) -> Path:
        """IMAGE_STORAGE_DIR as an absolute path (a relative value starts at the project root)."""
        return (PROJECT_ROOT / self.image_storage_dir).resolve()

    @property
    def model_path(self) -> Path:
        """MODEL_DIR as an absolute path: artifacts trained on real data."""
        return (PROJECT_ROOT / self.model_dir).resolve()

    @property
    def demo_model_path(self) -> Path:
        """DEMO_MODEL_DIR as an absolute path: artifacts trained on synthetic data."""
        return (PROJECT_ROOT / self.demo_model_dir).resolve()

    @property
    def ultralytics_config_path(self) -> Path:
        """ULTRALYTICS_CONFIG_DIR as an absolute path.

        A relative value starts at the project root.
        """
        return (PROJECT_ROOT / self.ultralytics_config_dir).resolve()

    @property
    def label_pool_path(self) -> Path:
        """LABEL_POOL_DIR as an absolute path (a relative value starts at the project root)."""
        return (PROJECT_ROOT / self.label_pool_dir).resolve()

    @property
    def label_pool_max_bytes(self) -> int:
        """LABEL_POOL_MAX_MB in bytes (1 MB = 1,000,000 bytes)."""
        return self.label_pool_max_mb * 1_000_000

    @property
    def data_source_stamp(self) -> Literal["real", "synthetic"]:
        """The data_source every new traffic_records row of this process gets:
        "synthetic" exactly when database_mode is "demo", otherwise "real".
        The one derived value of database_design 12.3."""
        return "synthetic" if self.database_mode == "demo" else "real"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the settings, reading the environment and ".env" on the first call only.

    The result is cached so that every part of one process sees the same
    values. A test that changes an environment variable calls
    "get_settings.cache_clear()" afterwards to have it read again.
    """
    return Settings()
