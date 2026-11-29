"""Phase 12 (contract section 2.4, file 1): the production rules that exist already.

Characterisation tests. They pass BEFORE the Phase 12 change and must keep
passing after it. They import only code that existed before Phase 12.

- PS-1  production with DEMO_MODE=true is refused (as values and as variables).
- PS-2  production with an empty JWT_SECRET_KEY is refused: the placeholder
        default applies, and production refuses the placeholder.
- PS-3  production with a 31-byte secret stops the API at start.
- PS-4  development and test accept a wildcard CORS setting, a plain http
        origin and a local database URL without sslmode (no change there).
- PS-14 the database guard refuses a production DATABASE_URL that names the
        test database, before any connection, and its message holds neither
        the URL nor the password.

No database is needed. Settings are built with Settings(_env_file=None, ...)
after every settings variable has been removed from the environment
(conftest.py sets APP_ENV=test for the whole run). Every secret and password
is made while the test runs. Every host name is a reserved ".invalid" name or
the loopback address of a port on which nothing listens.
"""

import secrets

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import Engine

import app.main as app_main
from app.core.config import TEST_DATABASE_NAME, Settings
from app.database.guard import DatabaseModeError
from app.main import check_database_mode, create_app

pytestmark = pytest.mark.usefixtures("restore_app_logging")


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove every settings variable of the real environment for one test."""
    for field_name in Settings.model_fields:
        monkeypatch.delenv(field_name.upper(), raising=False)
        monkeypatch.delenv(field_name, raising=False)


def good_secret() -> str:
    """A random secret of 64 characters, made for this test only."""
    return secrets.token_urlsafe(48)


# ---------------------------------------------------------------------
# PS-1: DEMO_MODE in production
# ---------------------------------------------------------------------
def test_ps1_demo_mode_in_production_is_refused_as_values() -> None:
    with pytest.raises(ValidationError) as caught:
        Settings(_env_file=None, app_env="production", demo_mode=True, jwt_secret_key=good_secret())

    assert "DEMO_MODE" in str(caught.value)


def test_ps1_demo_mode_in_production_is_refused_as_variables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DEMO_MODE", "true")
    monkeypatch.setenv("JWT_SECRET_KEY", good_secret())

    with pytest.raises(ValidationError) as caught:
        Settings(_env_file=None)

    assert "DEMO_MODE" in str(caught.value)


# ---------------------------------------------------------------------
# PS-2: an empty JWT_SECRET_KEY in production
# ---------------------------------------------------------------------
def test_ps2_an_empty_secret_in_production_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    # env_ignore_empty=True: "JWT_SECRET_KEY=" counts as "not set", so the
    # placeholder default applies, and production refuses the placeholder.
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("JWT_SECRET_KEY", "")

    with pytest.raises(ValidationError) as caught:
        Settings(_env_file=None)

    assert "JWT_SECRET_KEY" in str(caught.value)


# ---------------------------------------------------------------------
# PS-3: a short secret stops the API in production
# ---------------------------------------------------------------------
def test_ps3_a_31_byte_secret_stops_the_api_in_production(
    monkeypatch: pytest.MonkeyPatch, unreachable_engine: Engine
) -> None:
    monkeypatch.setattr(app_main, "get_engine", lambda: unreachable_engine)
    # A throw-away text of 31 bytes; it signs nothing.
    application = create_app(
        Settings(_env_file=None, app_env="production", jwt_secret_key="k" * 31)
    )

    with pytest.raises(RuntimeError) as caught:
        with TestClient(application):
            pass

    assert "JWT_SECRET_KEY" in str(caught.value)


# ---------------------------------------------------------------------
# PS-4: development and test do not change
# ---------------------------------------------------------------------
@pytest.mark.parametrize("app_env", ["development", "test"])
@pytest.mark.parametrize(
    "cors", ["*", "http://localhost:3000", "http://localhost:3000, http://127.0.0.1:8080"]
)
def test_ps4_development_and_test_accept_any_cors_and_a_local_url_without_sslmode(
    app_env: str, cors: str
) -> None:
    password = secrets.token_urlsafe(16)
    settings = Settings(
        _env_file=None,
        app_env=app_env,
        cors_allowed_origins=cors,
        database_url=f"postgresql+psycopg://causeway:{password}@127.0.0.1:5432/causeway_traffic",
    )

    assert settings.app_env == app_env
    assert settings.cors_allowed_origins == cors


# ---------------------------------------------------------------------
# PS-14: production never uses the test database (the existing guard)
# ---------------------------------------------------------------------
def test_ps14_the_guard_refuses_the_test_database_in_production_before_connecting(
    unreachable_engine: Engine,
) -> None:
    # The engine points at a closed port: a connection attempt could only end
    # as "database down" (a warning and None). DatabaseModeError therefore
    # proves that the name in the URL was refused before any connection.
    password = secrets.token_urlsafe(16)
    url = f"postgresql+psycopg://nobody:{password}@127.0.0.1:1/{TEST_DATABASE_NAME}"
    settings = Settings(
        _env_file=None, app_env="production", jwt_secret_key=good_secret(), database_url=url
    )

    with pytest.raises(DatabaseModeError) as caught:
        check_database_mode(unreachable_engine, settings)

    message = str(caught.value)
    assert TEST_DATABASE_NAME in message
    # Compared without an assert message, so a failure never prints a value.
    assert (password in message) is False
    assert (url in message) is False
    assert ("postgresql+psycopg" in message) is False
    assert ("127.0.0.1" in message) is False
