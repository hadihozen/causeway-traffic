"""Phase 12 (contract sections 3.2, 4.4, 5.3 and 6.2): the deployment files.

The files checked here are TEXT. Nothing is built and nothing is started:
the two Dockerfiles are "written, not built", and the production Compose file
is "validated with compose config only" (by a separate check outside this
suite). These tests only read the files.

- Part R: backend/requirements.txt (the API set) stays free of the ML stack,
  and each Dockerfile installs the right requirements file.
- Part D: the two Dockerfiles and the shared .dockerignore.
- Part E: the production environment template deploy/production.env.example.
- Part C: the production Compose file deploy/docker-compose.prod.yml.

Every test reads its files INSIDE the test (no read at module level), so the
tests of the files that existed before Phase 12 run even while the new files
are missing.

PyYAML comes into the venv only as a transitive dependency and is not pinned
in any requirements file. Part C imports it inside each test. There is no
importorskip, so a missing PyYAML shows as a failure, never as a silent skip.
"""

import json
import re
import secrets
import shlex
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr

from app.core.config import PROJECT_ROOT, Settings

BACKEND: Path = PROJECT_ROOT / "backend"
REQUIREMENTS_API: Path = BACKEND / "requirements.txt"
API_DOCKERFILE: Path = BACKEND / "Dockerfile"
WORKER_DOCKERFILE: Path = BACKEND / "Dockerfile.worker"
DOCKERIGNORE: Path = PROJECT_ROOT / ".dockerignore"
ENV_TEMPLATE: Path = PROJECT_ROOT / "deploy" / "production.env.example"
COMPOSE_PROD: Path = PROJECT_ROOT / "deploy" / "docker-compose.prod.yml"

# Packages of the ML stack that the API set must never name (contract 3.2).
ML_PACKAGES: frozenset[str] = frozenset(
    {
        "torch",
        "torchvision",
        "ultralytics",
        "opencv-python",
        "opencv-python-headless",
        "scikit-learn",
        "joblib",
    }
)

# The exact effective lines of .dockerignore (contract 4.2), in this order.
DOCKERIGNORE_LINES: list[str] = [
    "*",
    "!backend/app/",
    "!backend/alembic/",
    "!backend/alembic.ini",
    "!backend/requirements.txt",
    "!backend/requirements-ml.txt",
    "!ml/data/reference/school_holidays.csv",
    "**/__pycache__/",
    "**/*.pyc",
    "**/.env",
    "**/.env.*",
]

# Ports that the production Compose file must never publish: the real API,
# the demonstration API, the test-mode API and PostgreSQL.
FORBIDDEN_PORTS: frozenset[int] = frozenset({8000, 8001, 8011, 5432})


def secret_names() -> set[str]:
    """The variable names that hold a secret: every SecretStr field plus the database URLs."""
    names = {
        name.upper()
        for name, field in Settings.model_fields.items()
        if field.annotation is SecretStr
    }
    return names | {"DATABASE_URL", "TEST_DATABASE_URL", "DEMO_DATABASE_URL"}


def normalised_package(requirement_line: str) -> str:
    """The PEP 503 normalised package name of one requirement line."""
    name = re.split(r"[\s\[<>=!~;@]", requirement_line.strip(), maxsplit=1)[0]
    return re.sub(r"[-_.]+", "-", name).lower()


def requirement_lines(path: Path) -> list[str]:
    """The lines of a requirements file without comments and blank lines."""
    lines = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split(" #", 1)[0].strip()
        if line and not line.startswith("#"):
            lines.append(line)
    return lines


def dockerfile_instructions(path: Path) -> list[tuple[str, str]]:
    """The instructions of a Dockerfile as (KEYWORD, rest), with continuation lines joined."""
    instructions: list[tuple[str, str]] = []
    pending = ""
    for raw in path.read_text(encoding="utf-8").splitlines():
        stripped = raw.strip()
        if not pending and (not stripped or stripped.startswith("#")):
            continue
        if pending and stripped.startswith("#"):
            continue
        if stripped.endswith("\\"):
            pending += stripped[:-1] + " "
            continue
        line = pending + stripped
        pending = ""
        keyword, _, rest = line.partition(" ")
        instructions.append((keyword.upper(), rest.strip()))
    assert pending == "", "a Dockerfile ends inside a continued line"
    return instructions


def copy_sources(path: Path) -> list[str]:
    """Every source of every COPY instruction, without a trailing slash."""
    sources: list[str] = []
    for keyword, rest in dockerfile_instructions(path):
        if keyword != "COPY":
            continue
        words = [word for word in shlex.split(rest) if not word.startswith("--")]
        assert len(words) >= 2, "a COPY instruction needs a source and a destination"
        sources.extend(word.rstrip("/") for word in words[:-1])
    return sources


def cmd_text(path: Path) -> str:
    """The CMD of a Dockerfile (exec form) joined into one text."""
    commands = [rest for keyword, rest in dockerfile_instructions(path) if keyword == "CMD"]
    assert len(commands) == 1
    parts = json.loads(commands[0])
    assert isinstance(parts, list)
    return " ".join(parts)


def template_assignments() -> list[tuple[str, str]]:
    """The NAME=value lines of the production template, in file order."""
    assignments: list[tuple[str, str]] = []
    for raw in ENV_TEMPLATE.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        name, separator, value = line.partition("=")
        assert separator == "=", "every line that is not a comment must be NAME=value"
        assignments.append((name.strip(), value.strip()))
    return assignments


def compose_document() -> dict[str, Any]:
    """The production Compose file, read with PyYAML (imported here, see the docstring)."""
    import yaml

    document = yaml.safe_load(COMPOSE_PROD.read_text(encoding="utf-8"))
    assert isinstance(document, dict)
    return document


def environment_of(service: dict[str, Any]) -> dict[str, str | None]:
    """A service's environment as a dict; a name-only entry gives None."""
    environment = service.get("environment", [])
    if isinstance(environment, dict):
        return {str(k): (None if v is None else str(v)) for k, v in environment.items()}
    result: dict[str, str | None] = {}
    for entry in environment:
        name, separator, value = str(entry).partition("=")
        result[name] = value if separator else None
    return result


# ---------------------------------------------------------------------
# Part R: the requirement sets
# ---------------------------------------------------------------------
def test_df_r1_the_api_requirements_name_no_ml_package() -> None:
    # Characterisation: passes before Phase 12.
    names = {normalised_package(line) for line in requirement_lines(REQUIREMENTS_API)}

    assert names & ML_PACKAGES == set()


def test_df_r2_the_api_requirements_include_no_other_file_and_no_other_index() -> None:
    # Characterisation: passes before Phase 12.
    for line in requirement_lines(REQUIREMENTS_API):
        assert not line.startswith(("-r", "--requirement", "--extra-index-url", "--index-url"))


def test_df_r3_each_dockerfile_installs_its_own_requirements_file() -> None:
    api_runs = " ".join(rest for kw, rest in dockerfile_instructions(API_DOCKERFILE) if kw == "RUN")
    worker_runs = " ".join(
        rest for kw, rest in dockerfile_instructions(WORKER_DOCKERFILE) if kw == "RUN"
    )

    assert "pip install -r requirements.txt" in api_runs
    assert "requirements-ml.txt" not in API_DOCKERFILE.read_text(encoding="utf-8")
    assert "requirements-dev.txt" not in API_DOCKERFILE.read_text(encoding="utf-8")
    assert "pip install -r requirements-ml.txt" in worker_runs
    assert "requirements-dev.txt" not in WORKER_DOCKERFILE.read_text(encoding="utf-8")


# ---------------------------------------------------------------------
# Part D: the Dockerfiles and .dockerignore
# ---------------------------------------------------------------------
DOCKERFILES = pytest.mark.parametrize(
    "dockerfile", [API_DOCKERFILE, WORKER_DOCKERFILE], ids=["api", "worker"]
)


@DOCKERFILES
def test_df_d1_one_from_line_with_the_python_image_argument(dockerfile: Path) -> None:
    text = dockerfile.read_text(encoding="utf-8")
    instructions = dockerfile_instructions(dockerfile)
    froms = [rest for keyword, rest in instructions if keyword == "FROM"]
    image_args = [
        rest for keyword, rest in instructions if keyword == "ARG" and "PYTHON_IMAGE" in rest
    ]

    assert re.search(r"^\s*#\s*syntax\s*=", text, flags=re.IGNORECASE | re.MULTILINE) is None
    assert froms == ["${PYTHON_IMAGE}"]
    assert image_args == ["PYTHON_IMAGE=python:3.13-slim"]
    assert all(keyword != "HEALTHCHECK" for keyword, _ in instructions)


@DOCKERFILES
def test_df_d2_single_stage(dockerfile: Path) -> None:
    instructions = dockerfile_instructions(dockerfile)

    for keyword, rest in instructions:
        if keyword == "FROM":
            assert " as " not in f" {rest.lower()} "
        if keyword == "COPY":
            assert "--from" not in rest


@DOCKERFILES
def test_df_d3_the_last_user_before_cmd_is_10001(dockerfile: Path) -> None:
    instructions = dockerfile_instructions(dockerfile)
    keywords = [keyword for keyword, _ in instructions]
    cmd_index = keywords.index("CMD")
    users = [rest for keyword, rest in instructions[:cmd_index] if keyword == "USER"]

    assert users, "a USER line must come before CMD"
    assert users[-1] == "10001"


@DOCKERFILES
def test_df_d4_no_arg_or_env_line_names_a_secret(dockerfile: Path) -> None:
    names = secret_names()

    for keyword, rest in dockerfile_instructions(dockerfile):
        if keyword in ("ARG", "ENV"):
            words = set(re.findall(r"[A-Z][A-Z0-9_]*", rest))
            assert words & names == set()


def test_df_d5_the_api_command() -> None:
    command = cmd_text(API_DOCKERFILE)

    assert "${PORT:-10000}" in command
    assert "--host 0.0.0.0" in command
    assert "export APP_ENV=production" in command
    assert "uvicorn app.main:app" in command
    assert "--workers" not in command
    assert "--reload" not in command


def test_df_d6_the_worker_command() -> None:
    command = cmd_text(WORKER_DOCKERFILE)

    assert "export APP_ENV=production" in command
    assert "app.workers.scheduler" in command


def test_df_d7_the_copy_sources_are_exactly_the_allowed_files() -> None:
    assert sorted(copy_sources(API_DOCKERFILE)) == sorted(
        ["backend/requirements.txt", "backend/app", "backend/alembic", "backend/alembic.ini"]
    )
    assert sorted(copy_sources(WORKER_DOCKERFILE)) == sorted(
        [
            "backend/requirements.txt",
            "backend/requirements-ml.txt",
            "backend/app",
            "ml/data/reference/school_holidays.csv",
        ]
    )
    for dockerfile in (API_DOCKERFILE, WORKER_DOCKERFILE):
        assert all(keyword != "ADD" for keyword, _ in dockerfile_instructions(dockerfile))


def test_df_d8_the_dockerignore_lines() -> None:
    lines = [
        line.strip()
        for line in DOCKERIGNORE.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]

    assert lines == DOCKERIGNORE_LINES


@DOCKERFILES
def test_df_d9_the_header_says_written_not_built(dockerfile: Path) -> None:
    header = dockerfile.read_text(encoding="utf-8").split("\nARG", 1)[0]

    assert "Written, not built" in header


# ---------------------------------------------------------------------
# Part E: the production environment template
# ---------------------------------------------------------------------
FIXED_TEMPLATE_VALUES: dict[str, str] = {
    "APP_ENV": "production",
    "DEMO_MODE": "false",
    "LOG_LEVEL": "INFO",
}


def test_df_e1_every_value_is_empty_except_the_three_fixed_ones() -> None:
    for name, value in template_assignments():
        assert value == FIXED_TEMPLATE_VALUES.get(name, ""), name


def test_df_e2_every_name_is_a_settings_variable() -> None:
    known = {name.upper() for name in Settings.model_fields}

    for name, _ in template_assignments():
        assert name in known, name


def test_df_e3_the_required_names_are_present() -> None:
    names = [name for name, _ in template_assignments()]

    for required in ("DATABASE_URL", "JWT_SECRET_KEY", "APP_ENV", "DEMO_MODE"):
        assert required in names
    assert len(names) == len(set(names)), "a name is listed twice"
    assert "PORT" not in names


def test_df_e4_no_placeholder_password_and_no_url_outside_comments() -> None:
    for raw in ENV_TEMPLATE.read_text(encoding="utf-8").splitlines():
        if raw.strip().startswith("#"):
            continue
        assert "change-me" not in raw
        assert "@" not in raw
        assert "://" not in raw


def test_df_e5_the_template_builds_production_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.production_checks import production_problems

    for field_name in Settings.model_fields:
        monkeypatch.delenv(field_name.upper(), raising=False)
        monkeypatch.delenv(field_name, raising=False)
    password = secrets.token_urlsafe(16)
    monkeypatch.setenv("JWT_SECRET_KEY", secrets.token_urlsafe(48))
    monkeypatch.setenv(
        "DATABASE_URL",
        f"postgresql+psycopg://user:{password}@pooler.example.invalid:5432/postgres"
        "?sslmode=require",
    )

    settings = Settings(_env_file=ENV_TEMPLATE)

    assert settings.app_env == "production"
    assert settings.demo_mode is False
    assert settings.database_mode == "real"
    assert production_problems(settings) == []


def test_df_e6_the_header_warns_that_a_filled_copy_would_be_committed() -> None:
    text = ENV_TEMPLATE.read_text(encoding="utf-8")

    assert "a copy named production.env would be committed" in " ".join(text.split())


# ---------------------------------------------------------------------
# Part C: the production Compose file
# ---------------------------------------------------------------------
def test_df_c1_the_project_name() -> None:
    assert compose_document()["name"] == "causeway-prod"


def test_df_c2_the_services_are_api_and_worker_only() -> None:
    assert set(compose_document()["services"]) == {"api", "worker"}


def test_df_c3_only_the_api_publishes_a_port_and_only_on_this_pc() -> None:
    services = compose_document()["services"]

    assert "ports" not in services["worker"]
    ports = services["api"]["ports"]
    assert ports
    for entry in ports:
        text = str(entry)
        assert text.startswith("127.0.0.1:")
        numbers = {int(part) for part in text.split(":")[1:] if part.isdigit()}
        assert numbers & FORBIDDEN_PORTS == set()


def test_df_c4_the_volumes_are_new_and_never_the_development_ones() -> None:
    document = compose_document()

    volumes = document.get("volumes") or {}
    assert volumes
    for key, volume in volumes.items():
        assert key.startswith("causeway_prod_")
        assert volume["name"].startswith("causeway_prod_")
    raw = COMPOSE_PROD.read_text(encoding="utf-8")
    assert "causeway_pgdata" not in raw
    assert "causeway_pgadmin" not in raw


def test_df_c5_both_services_are_fixed_to_production_without_demo_mode() -> None:
    for service in compose_document()["services"].values():
        environment = environment_of(service)
        assert environment["APP_ENV"] == "production"
        assert environment["DEMO_MODE"] == "false"


def test_df_c6_secrets_are_named_only_and_nothing_is_interpolated() -> None:
    names = secret_names()
    raw = COMPOSE_PROD.read_text(encoding="utf-8")

    assert "${" not in raw
    for service in compose_document()["services"].values():
        assert "env_file" not in service
        for name, value in environment_of(service).items():
            if name in names:
                assert value is None, name


def test_df_c7_the_build_files_and_the_context() -> None:
    services = compose_document()["services"]

    for name, dockerfile in (
        ("api", "backend/Dockerfile"),
        ("worker", "backend/Dockerfile.worker"),
    ):
        build = services[name]["build"]
        assert build["context"] == ".."
        assert build["dockerfile"] == dockerfile
        assert "target" not in build


def test_df_c8_the_models_mount_is_read_only() -> None:
    worker = compose_document()["services"]["worker"]

    mounts = [str(volume) for volume in worker["volumes"] if "/app/ml/models" in str(volume)]
    assert len(mounts) == 1
    assert mounts[0].endswith(":ro")


def test_df_c9_the_header_states_what_was_checked_and_the_difference() -> None:
    header = " ".join(COMPOSE_PROD.read_text(encoding="utf-8").split("\nname:", 1)[0].split())

    assert "Validated with compose config only" in header
    assert "differs from deployment_guide 3.3" in header


# ---------------------------------------------------------------------
# Phase 12 fix step: the documented commands and warnings
# ---------------------------------------------------------------------
def compose_header_commands() -> list[str]:
    """The "docker compose" command lines written in the Compose file's header."""
    header = COMPOSE_PROD.read_text(encoding="utf-8").split("\nname:", 1)[0]
    lines = [line.lstrip("#").strip() for line in header.splitlines()]
    return [line for line in lines if line.startswith("docker compose")]


def test_df_c10_every_documented_command_names_the_project_and_the_file() -> None:
    # A COMPOSE_PROJECT_NAME variable in the shell overrides "name:" in the
    # file. "-p causeway-prod" on the command line wins over both.
    commands = compose_header_commands()

    assert commands
    for command in commands:
        words = shlex.split(command)
        assert "-p" in words
        assert words[words.index("-p") + 1] == "causeway-prod"
        assert "-f" in words
        assert words[words.index("-f") + 1] == "deploy/docker-compose.prod.yml"
        assert "--remove-orphans" not in words
        if "config" in words:
            assert "--no-interpolate" in words


def test_df_c11_the_header_warns_about_the_project_name_orphans_and_plain_config() -> None:
    header = " ".join(COMPOSE_PROD.read_text(encoding="utf-8").split("\nname:", 1)[0].split())

    assert "COMPOSE_PROJECT_NAME" in header
    assert "Never use --remove-orphans" in header
    assert "Keep --no-interpolate" in header


def test_df_e7_the_template_says_which_commands_run_the_production_url_check() -> None:
    text = " ".join(ENV_TEMPLATE.read_text(encoding="utf-8").split())

    assert "Alembic does not run the production URL check" not in text
    assert "Alembic runs the production URL check" in text
    assert "forecast and ML commands do not" in text
    assert "alembic current" in text
