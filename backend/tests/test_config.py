"""Tests of the settings module (app/core/config.py). No database is needed.

What is checked:
- the defaults equal the values in ".env.example", and both list the same variables;
- an environment variable wins over the ".env" file, which wins over the default;
- which database URL is chosen in test, demonstration and real mode;
- the combinations the settings must refuse (demonstration mode in production,
  a placeholder secret in production, a wrong demonstration database name);
- secrets and database passwords never appear in repr() or in an error message.

How a test builds its settings: "Settings(_env_file=None, name=value, ...)".
"_env_file=None" switches the ".env" file off, and the fixture
"clean_environment" removes the settings variables from the process
environment, so a test sees only the defaults and what it passes itself. The
student's own ".env" therefore cannot change a result here.

Secrets used below are generated while the test runs (secrets.token_...), so
no secret is written in this file.

Status: written without being run.
"""

import re
import secrets
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import (
    DEMO_DATABASE_NAME,
    DEV_DATABASE_NAME,
    PROJECT_ROOT,
    TEST_DATABASE_NAME,
    Settings,
    database_name_from_url,
    get_settings,
    safe_database_url,
)

ENV_EXAMPLE: Path = PROJECT_ROOT / ".env.example"

# Variables in ".env.example" that only Docker Compose reads. They are not
# fields of Settings.
DOCKER_ONLY_PREFIXES: tuple[str, ...] = ("POSTGRES_", "PGADMIN_")


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Hide every settings variable of the real environment from the test.

    conftest.py sets APP_ENV=test for the whole run, and the PowerShell window
    may hold more variables. monkeypatch removes them for one test and puts
    them back afterwards.
    """
    for field_name in Settings.model_fields:
        monkeypatch.delenv(field_name.upper(), raising=False)
        monkeypatch.delenv(field_name, raising=False)


def make_settings(**values: object) -> Settings:
    """Build settings from the defaults plus the given values, reading no ".env" file."""
    return Settings(_env_file=None, **values)


def env_example_names() -> list[str]:
    """Return the variable names defined in ".env.example", in file order."""
    names: list[str] = []
    for line in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^([A-Z][A-Z0-9_]*)=", line)
        if match:
            names.append(match.group(1))
    return names


# ---------------------------------------------------------------------
# Defaults and ".env.example"
# ---------------------------------------------------------------------
def test_defaults_are_the_documented_development_values() -> None:
    settings = make_settings()

    assert settings.app_env == "development"
    assert settings.log_level == "INFO"
    assert settings.api_host == "127.0.0.1"
    assert settings.api_port == 8000
    assert settings.demo_mode is False
    assert settings.jwt_algorithm == "HS256"
    assert settings.access_token_expire_minutes == 30
    assert settings.traffic_image_source == "datagovsg"
    assert database_name_from_url(settings.database_url) == DEV_DATABASE_NAME
    assert database_name_from_url(settings.test_database_url) == TEST_DATABASE_NAME
    assert database_name_from_url(settings.demo_database_url) == DEMO_DATABASE_NAME


def test_database_name_constants_are_the_fixed_names() -> None:
    assert DEV_DATABASE_NAME == "causeway_traffic"
    assert TEST_DATABASE_NAME == "causeway_traffic_test"
    assert DEMO_DATABASE_NAME == "causeway_traffic_demo"


def test_settings_fields_and_env_example_list_the_same_variables() -> None:
    documented = {
        name.lower() for name in env_example_names() if not name.startswith(DOCKER_ONLY_PREFIXES)
    }

    assert documented == set(Settings.model_fields)


def test_env_example_values_equal_the_defaults() -> None:
    # Reading ".env.example" as if it were ".env" must give exactly the
    # defaults: the template and the code then describe the same starting point.
    from_template = Settings(_env_file=ENV_EXAMPLE)
    from_defaults = make_settings()

    assert from_template.model_dump() == from_defaults.model_dump()


# ---------------------------------------------------------------------
# Where a value comes from
# ---------------------------------------------------------------------
def test_environment_variable_overrides_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("API_PORT", "9001")
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "http://localhost:3000")

    settings = make_settings()

    assert settings.api_port == 9001
    assert settings.cors_allowed_origins == "http://localhost:3000"


def test_environment_variable_wins_over_the_env_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    env_file = tmp_path / "test.env"
    env_file.write_text("API_PORT=7000\nLOG_LEVEL=WARNING\n", encoding="utf-8")
    assert Settings(_env_file=env_file).api_port == 7000

    monkeypatch.setenv("API_PORT", "9001")
    settings = Settings(_env_file=env_file)

    assert settings.api_port == 9001
    # A variable that is only in the file still comes from the file.
    assert settings.log_level == "WARNING"


def test_empty_environment_variable_counts_as_not_set(monkeypatch: pytest.MonkeyPatch) -> None:
    # "API_PORT=" in ".env" means "use the default", not "convert an empty text".
    monkeypatch.setenv("API_PORT", "")

    assert make_settings().api_port == 8000


def test_mode_and_log_level_are_tidied(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", " Development ")
    monkeypatch.setenv("LOG_LEVEL", "debug")

    settings = make_settings()

    assert settings.app_env == "development"
    assert settings.log_level == "DEBUG"


def test_unknown_app_env_is_refused() -> None:
    with pytest.raises(ValidationError):
        make_settings(app_env="staging")


# ---------------------------------------------------------------------
# Which database is used
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("app_env", "demo_mode", "expected_mode", "expected_database"),
    [
        ("development", False, "real", DEV_DATABASE_NAME),
        ("development", True, "demo", DEMO_DATABASE_NAME),
        ("test", False, "test", TEST_DATABASE_NAME),
        # APP_ENV=test wins over DEMO_MODE: a test run never reaches another database.
        ("test", True, "test", TEST_DATABASE_NAME),
    ],
)
def test_active_database_url_follows_the_mode(
    app_env: str, demo_mode: bool, expected_mode: str, expected_database: str
) -> None:
    settings = make_settings(app_env=app_env, demo_mode=demo_mode)

    assert settings.database_mode == expected_mode
    assert database_name_from_url(settings.active_database_url) == expected_database


def test_production_uses_the_real_database_url() -> None:
    settings = make_settings(app_env="production", jwt_secret_key=secrets.token_urlsafe(48))

    assert settings.database_mode == "real"
    assert settings.active_database_url == settings.database_url


# ---------------------------------------------------------------------
# Combinations that must be refused
# ---------------------------------------------------------------------
def test_demo_mode_is_refused_in_production() -> None:
    with pytest.raises(ValidationError, match="DEMO_MODE"):
        make_settings(
            app_env="production", demo_mode=True, jwt_secret_key=secrets.token_urlsafe(48)
        )


def test_placeholder_secret_is_refused_in_production() -> None:
    # The default secret is the "change-me..." placeholder of ".env.example".
    with pytest.raises(ValidationError, match="JWT_SECRET_KEY"):
        make_settings(app_env="production")


@pytest.mark.parametrize("app_env", ["development", "test"])
def test_placeholder_secret_is_accepted_outside_production(app_env: str) -> None:
    settings = make_settings(app_env=app_env)

    assert "change-me" in settings.jwt_secret_key.get_secret_value()


def test_demo_database_url_must_name_the_demo_database() -> None:
    with pytest.raises(ValidationError, match="DEMO_DATABASE_URL"):
        make_settings(demo_database_url=make_settings().database_url)


@pytest.mark.parametrize("field_name", ["database_url", "test_database_url"])
def test_other_urls_must_not_name_the_demo_database(field_name: str) -> None:
    demo_url = make_settings().demo_database_url

    with pytest.raises(ValidationError, match=field_name.upper()):
        make_settings(**{field_name: demo_url})


def test_demo_model_folder_must_be_apart_from_the_real_one() -> None:
    with pytest.raises(ValidationError, match="DEMO_MODEL_DIR"):
        make_settings(model_dir="ml/models", demo_model_dir="ml/models/demo")


# ---------------------------------------------------------------------
# Secrets stay hidden
# ---------------------------------------------------------------------
def test_secrets_and_passwords_are_not_in_repr() -> None:
    jwt_secret = secrets.token_urlsafe(48)
    lta_key = secrets.token_urlsafe(24)
    data_gov_key = secrets.token_urlsafe(24)
    password = secrets.token_hex(12)
    url = "postgresql+psycopg://causeway:" + password + "@localhost:5432/"
    settings = make_settings(
        jwt_secret_key=jwt_secret,
        lta_account_key=lta_key,
        data_gov_sg_api_key=data_gov_key,
        database_url=url + DEV_DATABASE_NAME,
        test_database_url=url + TEST_DATABASE_NAME,
        demo_database_url=url + DEMO_DATABASE_NAME,
    )

    shown = repr(settings) + str(settings)

    for hidden in (jwt_secret, lta_key, data_gov_key, password):
        assert hidden not in shown
    # The values are still there for the code that needs them.
    assert settings.jwt_secret_key.get_secret_value() == jwt_secret
    assert password in settings.active_database_url


def test_safe_database_url_hides_the_password() -> None:
    password = secrets.token_hex(12)
    url = "postgresql+psycopg://causeway:" + password + "@localhost:5432/" + DEV_DATABASE_NAME
    settings = make_settings(database_url=url)

    assert password not in settings.safe_active_database_url
    assert DEV_DATABASE_NAME in settings.safe_active_database_url
    assert password not in safe_database_url(url)
    # Text that is not a URL is not echoed back either.
    assert password not in safe_database_url("no-scheme-" + password)


def test_validation_error_does_not_echo_the_rejected_value() -> None:
    rejected = "not-a-number-" + secrets.token_hex(8)

    with pytest.raises(ValidationError) as caught:
        make_settings(api_port=rejected)

    assert rejected not in str(caught.value)


def test_broken_database_url_is_refused_without_showing_it() -> None:
    password = secrets.token_hex(12)

    with pytest.raises(ValidationError, match="DATABASE_URL") as caught:
        make_settings(database_url="no-scheme-" + password)

    assert password not in str(caught.value)


def test_database_name_from_url() -> None:
    url = "postgresql+psycopg://causeway:" + secrets.token_hex(6) + "@localhost:5432/some_name"

    assert database_name_from_url(url) == "some_name"
    with pytest.raises(ValueError):
        database_name_from_url("this is not a url")


# ---------------------------------------------------------------------
# Derived values
# ---------------------------------------------------------------------
def test_cors_origins_are_split_at_the_commas() -> None:
    settings = make_settings(cors_allowed_origins="http://localhost:3000, https://example.com ,")

    assert settings.cors_allowed_origins_list == ["http://localhost:3000", "https://example.com"]


def test_empty_cors_setting_gives_an_empty_list() -> None:
    assert make_settings().cors_allowed_origins_list == []


def test_folder_settings_become_absolute_paths_under_the_project_root() -> None:
    settings = make_settings()

    assert settings.image_storage_path == (PROJECT_ROOT / "backend/storage/images").resolve()
    assert settings.model_path == (PROJECT_ROOT / "ml/models").resolve()
    assert settings.demo_model_path == (PROJECT_ROOT / "ml/data/synthetic/models").resolve()
    assert settings.image_storage_path.is_absolute()


# ---------------------------------------------------------------------
# get_settings()
# ---------------------------------------------------------------------
def test_get_settings_is_cached_and_follows_app_env(monkeypatch: pytest.MonkeyPatch) -> None:
    # This is the one test here that reads the real ".env" file, because that
    # is what get_settings() does. APP_ENV is set as conftest.py sets it.
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DEMO_MODE", "false")
    get_settings.cache_clear()
    try:
        first = get_settings()

        assert get_settings() is first
        assert first.app_env == "test"
        assert first.database_mode == "test"
        # Compared outside the assert: this test reads the real ".env", and a
        # failed "==" between two URLs would make pytest print both of them,
        # password included.
        uses_test_url = first.active_database_url == first.test_database_url
        assert uses_test_url
    finally:
        # Forget the object built under this test's environment. The next
        # caller reads the settings again, under the environment of the run.
        get_settings.cache_clear()
