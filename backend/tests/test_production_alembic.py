"""Phase 12 follow-up: Alembic checks the production database URL (P-3, P-4).

Why: before this check, "alembic upgrade head" with APP_ENV=production and no
DATABASE_URL in the shell fell back to the DATABASE_URL in ".env" and would
have migrated the owner's local real database. Now an online Alembic run with
APP_ENV=production refuses the URL it is about to use, BEFORE it opens any
connection, with the same rules as the API and the worker
(app/core/production_checks.py):

- AL-1 the URL Alembic will use is checked, not only settings.database_url
  (a caller may set "sqlalchemy.url");
- AL-2 the placeholder URL (DATABASE_URL never set) is refused;
- AL-3 the ".env" fallback to a local database is refused;
- AL-4 a managed TLS URL passes the check and Alembic goes on to connect;
- AL-5 outside production nothing changes;
- AL-6 the message repeats no host or password;
- AL-7 offline mode (--sql) opens no connection and is not checked.

No database is needed and none is reached: sqlalchemy.create_engine is
replaced by a stub that records the call and stops the run. The settings are
built with _env_file=None, so the owner's ".env" is never read. Every
password is made while the test runs, and every remote host is a reserved
".invalid" name.
"""

import io
import secrets
from pathlib import Path

import pytest
import sqlalchemy
import sqlalchemy.engine
from alembic import command
from alembic.config import Config

import app.core.config as config_module
from app.core.config import Settings
from app.core.production_checks import ProductionDatabaseError
from app.database.guard import DatabaseModeError

pytestmark = pytest.mark.usefixtures("restore_app_logging")

ALEMBIC_INI: Path = Path(__file__).resolve().parents[1] / "alembic.ini"
POOLER_HOST: str = "pooler.example.invalid"


class ReachedConnect(Exception):
    """Raised by the stub create_engine: Alembic got past every check."""


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove every settings variable of the real environment for one test."""
    for field_name in Settings.model_fields:
        monkeypatch.delenv(field_name.upper(), raising=False)
        monkeypatch.delenv(field_name, raising=False)


@pytest.fixture
def engine_calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Replace sqlalchemy.create_engine; env.py imports it when Alembic runs it."""
    calls: list[str] = []

    def fake_create_engine(url: object, *args: object, **kwargs: object) -> None:
        calls.append(str(url))
        raise ReachedConnect

    # Both public names, so a later env.py that imports either one still
    # reaches the stub and never a real database.
    monkeypatch.setattr(sqlalchemy, "create_engine", fake_create_engine)
    monkeypatch.setattr(sqlalchemy.engine, "create_engine", fake_create_engine)
    return calls


def managed_url(password: str, *, host: str = POOLER_HOST, query: str = "") -> str:
    """A made-up session-pooler URL of the shape in deployment_guide 6.3."""
    return f"postgresql+psycopg://user:{password}@{host}:5432/postgres{query}"


def use_settings(monkeypatch: pytest.MonkeyPatch, app_env: str, **values: object) -> Settings:
    """Make get_settings() return these settings (env.py imports it when run)."""
    values.setdefault("jwt_secret_key", secrets.token_urlsafe(48))
    settings = Settings(_env_file=None, app_env=app_env, **values)
    monkeypatch.setattr(config_module, "get_settings", lambda: settings)
    return settings


def alembic_config(url: str | None = None, output: io.StringIO | None = None) -> Config:
    """An Alembic Config for backend/alembic.ini; "url" sets sqlalchemy.url."""
    cfg = Config(str(ALEMBIC_INI), output_buffer=output)
    if url is not None:
        cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def test_al1_the_url_alembic_uses_is_checked_not_only_the_settings(
    monkeypatch: pytest.MonkeyPatch, engine_calls: list[str]
) -> None:
    password = secrets.token_urlsafe(16)
    use_settings(
        monkeypatch, "production", database_url=managed_url(password, query="?sslmode=require")
    )
    local = managed_url(password, host="127.0.0.1", query="?sslmode=require")
    with pytest.raises(ProductionDatabaseError, match="local database"):
        command.upgrade(alembic_config(local), "head")
    assert engine_calls == []


def test_al1_a_good_caller_url_passes_even_when_the_settings_url_is_the_placeholder(
    monkeypatch: pytest.MonkeyPatch, engine_calls: list[str]
) -> None:
    use_settings(monkeypatch, "production")  # settings: the placeholder URL
    password = "pa%" + secrets.token_urlsafe(16)  # a "%" exercises the escaping path
    url = managed_url(password, query="?sslmode=require")
    with pytest.raises(ReachedConnect):
        command.upgrade(alembic_config(url), "head")
    assert engine_calls == [url]


def test_al2_the_placeholder_url_is_refused_in_production(
    monkeypatch: pytest.MonkeyPatch, engine_calls: list[str]
) -> None:
    use_settings(monkeypatch, "production")  # DATABASE_URL never set: the default
    with pytest.raises(DatabaseModeError, match="placeholder"):
        command.upgrade(alembic_config(), "head")
    assert engine_calls == []


def test_al3_the_env_file_fallback_to_a_local_database_is_refused(
    monkeypatch: pytest.MonkeyPatch, engine_calls: list[str]
) -> None:
    password = secrets.token_urlsafe(16)
    use_settings(
        monkeypatch,
        "production",
        database_url=managed_url(password, host="localhost", query="?sslmode=require"),
    )
    with pytest.raises(DatabaseModeError, match="local database"):
        command.upgrade(alembic_config(), "head")
    assert engine_calls == []


def test_al4_a_managed_tls_url_passes_and_alembic_goes_on_to_connect(
    monkeypatch: pytest.MonkeyPatch, engine_calls: list[str]
) -> None:
    password = secrets.token_urlsafe(16)
    url = managed_url(password, query="?sslmode=require")
    use_settings(monkeypatch, "production", database_url=url)
    with pytest.raises(ReachedConnect):
        command.upgrade(alembic_config(), "head")
    assert engine_calls == [url]


@pytest.mark.parametrize("app_env", ["development", "test"])
def test_al5_outside_production_a_local_url_is_not_checked(
    monkeypatch: pytest.MonkeyPatch, engine_calls: list[str], app_env: str
) -> None:
    use_settings(monkeypatch, app_env)
    # No sslmode: production would refuse this URL. The host is a reserved
    # name, so even a missed stub could never reach a real database.
    url = managed_url(secrets.token_urlsafe(16))
    with pytest.raises(ReachedConnect):
        command.upgrade(alembic_config(url), "head")
    assert engine_calls == [url]


def test_al6_the_message_repeats_no_host_or_password(
    monkeypatch: pytest.MonkeyPatch, engine_calls: list[str]
) -> None:
    password = secrets.token_urlsafe(16)
    use_settings(monkeypatch, "production")
    bad = managed_url(password, host="db.localhost")  # local and no sslmode
    with pytest.raises(DatabaseModeError) as refused:
        command.upgrade(alembic_config(bad), "head")
    message = str(refused.value)
    assert "DATABASE_URL" in message
    assert (password in message) is False
    assert ("db.localhost" in message) is False
    assert engine_calls == []


def test_al7_offline_mode_is_not_checked_and_opens_no_connection(
    monkeypatch: pytest.MonkeyPatch, engine_calls: list[str]
) -> None:
    use_settings(monkeypatch, "production")  # placeholder URL: only the dialect is used
    output = io.StringIO()
    command.upgrade(alembic_config(output=output), "head", sql=True)
    assert "CREATE TABLE" in output.getvalue()
    assert engine_calls == []
