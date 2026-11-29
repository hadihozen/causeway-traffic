"""Tests of the ten computer-vision settings of Phase 5 (contract section 3). No database.

What is checked:
- T-F-01: ".env.example" holds the ten names once, with the defaults of the
  contract, a comment line directly above each, consecutive, in a new section
  after DEMO_MODEL_DIR and before DEMO_MODE (SET-1, SET-3);
- T-F-02: defaults and types of the ten fields (SET-1);
- T-F-03: the bounds of the number settings and the choices of
  LABEL_POOL_EVERY_HOURS (section 3);
- T-F-04: LABEL_POOL_DIR around IMAGE_STORAGE_DIR and LABEL_PAGE_PORT ==
  API_PORT are refused; the messages name the variable, never the value (SET-4);
- T-F-05: data_source_stamp (SET-6);
- T-F-06: the four new properties.

How a test builds its settings: "Settings(_env_file=None, name=value, ...)".
The fixture below removes the Phase 4 and Phase 5 variables from the
environment, so neither the owner's ".env" nor the PowerShell window can
change a result. The expected values are typed from the contract.
"""

import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import PROJECT_ROOT, Settings
from tests.collection_fixtures import COLLECTOR_ENV_NAMES
from tests.cv_fixtures import CV_ENV_NAMES

ENV_EXAMPLE: Path = PROJECT_ROOT / ".env.example"

# The ten variables and their defaults, in the order of the contract (section 3).
CV_DEFAULTS_IN_ENV_EXAMPLE: dict[str, str] = {
    "DETECTION_ENABLED": "false",
    "DETECTION_INTERVAL_SECONDS": "60",
    "DETECTOR_THREADS": "12",
    "ULTRALYTICS_CONFIG_DIR": "ml/data/interim/ultralytics",
    "LABEL_POOL_ENABLED": "true",
    "LABEL_POOL_DIR": "ml/data/raw/label_pool",
    "LABEL_POOL_MAX_MB": "2000",
    "LABEL_POOL_EVERY_HOURS": "1",
    "LABEL_PAGE_PORT": "8765",
    "TRAFFIC_CURRENT_MAX_AGE_SECONDS": "900",
}

# The same ten as fields of Settings: (default, type).
CV_FIELD_DEFAULTS: dict[str, tuple[object, type]] = {
    "detection_enabled": (False, bool),
    "detection_interval_seconds": (60, int),
    "detector_threads": (12, int),
    "ultralytics_config_dir": ("ml/data/interim/ultralytics", str),
    "label_pool_enabled": (True, bool),
    "label_pool_dir": ("ml/data/raw/label_pool", str),
    "label_pool_max_mb": (2000, int),
    "label_pool_every_hours": (1, int),
    "label_page_port": (8765, int),
    "traffic_current_max_age_seconds": (900, int),
}


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove the Phase 4 and Phase 5 variables from the environment (TST-9)."""
    for name in (*CV_ENV_NAMES, *COLLECTOR_ENV_NAMES, "API_PORT"):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)


def make_settings(**values: object) -> Settings:
    """Build settings from the defaults plus the given values; the .env file is not read."""
    return Settings(_env_file=None, **values)


def env_example_lines() -> list[str]:
    """Return the lines of .env.example."""
    return ENV_EXAMPLE.read_text(encoding="utf-8").splitlines()


def line_index(lines: list[str], name: str) -> int:
    """The index of the one line that sets this variable (fails when it is not exactly one)."""
    found = [index for index, line in enumerate(lines) if line.startswith(f"{name}=")]
    assert len(found) == 1, f"{name} is set {len(found)} times in .env.example"
    return found[0]


def messages_of(error: ValidationError) -> list[str]:
    """The "msg" texts of a ValidationError (without pydantic's echo of the input)."""
    return [str(item["msg"]) for item in error.errors()]


# ---------------------------------------------------------------------
# T-F-01: .env.example (SET-1, SET-3)
# ---------------------------------------------------------------------
def test_the_list_of_ten_names_matches_the_fixture_constant() -> None:
    """T-F-01 (SET-1): CV_ENV_NAMES of the fixtures are the ten names of section 3."""
    assert list(CV_ENV_NAMES) == list(CV_DEFAULTS_IN_ENV_EXAMPLE)


@pytest.mark.parametrize(("name", "default"), list(CV_DEFAULTS_IN_ENV_EXAMPLE.items()))
def test_env_example_holds_each_name_once_with_its_default(name: str, default: str) -> None:
    """T-F-01 (SET-1): one line per variable, holding the default of section 3."""
    lines = env_example_lines()

    # Rule (contract SET-1): the same default in .env.example and in Settings.
    assert lines[line_index(lines, name)] == f"{name}={default}"


@pytest.mark.parametrize("name", list(CV_DEFAULTS_IN_ENV_EXAMPLE))
def test_env_example_has_a_comment_line_directly_above_each_name(name: str) -> None:
    """T-F-01 (section 3): "# " plus more than 20 ASCII characters directly above."""
    lines = env_example_lines()

    above = lines[line_index(lines, name) - 1]

    assert above.startswith("# "), f"the line above {name} is not a comment line"
    assert len(above) > len("# ") + 20, f"the comment above {name} says almost nothing"
    assert above.isascii(), f"the comment above {name} is not plain ASCII"


def test_env_example_puts_the_ten_names_together_between_demo_model_dir_and_demo_mode() -> None:
    """T-F-01 (section 3): consecutive (comment, variable) pairs after DEMO_MODEL_DIR and
    before DEMO_MODE."""
    lines = env_example_lines()

    indexes = [line_index(lines, name) for name in CV_DEFAULTS_IN_ENV_EXAMPLE]

    assert indexes == [indexes[0] + 2 * step for step in range(len(indexes))]
    assert indexes[0] > line_index(lines, "DEMO_MODEL_DIR")
    assert indexes[-1] < line_index(lines, "DEMO_MODE")
    # Nothing else is set between DEMO_MODEL_DIR and DEMO_MODE.
    between = lines[line_index(lines, "DEMO_MODEL_DIR") + 1 : line_index(lines, "DEMO_MODE")]
    set_names = [line.split("=", 1)[0] for line in between if re.match(r"^[A-Z][A-Z0-9_]*=", line)]
    assert set_names == list(CV_DEFAULTS_IN_ENV_EXAMPLE)


def test_env_example_section_header_says_the_numbers_are_starting_values() -> None:
    """T-F-01 (SET-3): the section header and its note that numbers are not findings."""
    lines = env_example_lines()

    header = "# Computer vision (used by the worker, the ML tools and the API, Phase 5)"
    assert lines.count(header) == 1
    header_index = lines.index(header)
    assert header_index > line_index(lines, "DEMO_MODEL_DIR")
    assert header_index < line_index(lines, "DETECTION_ENABLED")
    section = "\n".join(lines[header_index : line_index(lines, "DETECTION_ENABLED")])
    assert "a convention and not a finding" in section
    assert all(line.isascii() for line in lines)


@pytest.mark.parametrize(
    "name",
    [
        "DETECTION_INTERVAL_SECONDS",
        "DETECTOR_THREADS",
        "LABEL_POOL_MAX_MB",
        "LABEL_POOL_EVERY_HOURS",
    ],
)
def test_comments_of_the_numbers_call_them_starting_values(name: str) -> None:
    """T-F-01 (SET-3): the comment of a number says it is a starting value."""
    lines = env_example_lines()

    above = lines[line_index(lines, name) - 1]

    assert "starting value" in above


def test_settings_reads_the_ten_values_of_env_example() -> None:
    """T-F-01 (SET-1): reading .env.example gives the defaults of the ten fields."""
    from_file = Settings(_env_file=ENV_EXAMPLE)

    for field, (default, _) in CV_FIELD_DEFAULTS.items():
        assert getattr(from_file, field) == default, field


# ---------------------------------------------------------------------
# T-F-02: defaults and types (SET-1)
# ---------------------------------------------------------------------
@pytest.mark.parametrize(("field", "expected"), list(CV_FIELD_DEFAULTS.items()))
def test_each_field_has_its_default_and_type(field: str, expected: tuple[object, type]) -> None:
    """T-F-02 (SET-1): the default and the Python type of each new field."""
    default, kind = expected

    value = getattr(make_settings(), field)

    assert type(value) is kind
    assert value == default


def test_the_ten_fields_follow_the_storage_block_in_the_contract_order() -> None:
    """T-F-02 (section 3): the fields are in this order, after demo_model_dir, before demo_mode."""
    names = list(Settings.model_fields)

    start = names.index("detection_enabled")
    assert names[start : start + 10] == list(CV_FIELD_DEFAULTS)
    assert names.index("demo_model_dir") < start
    assert names.index("demo_mode") == start + 10


def test_an_environment_variable_sets_a_new_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    """T-F-02 (SET-1): the settings read the ten names from the environment."""
    monkeypatch.setenv("DETECTION_ENABLED", "true")
    monkeypatch.setenv("DETECTOR_THREADS", "8")
    monkeypatch.setenv("LABEL_POOL_EVERY_HOURS", "6")

    settings = make_settings()

    assert settings.detection_enabled is True
    assert settings.detector_threads == 8
    assert settings.label_pool_every_hours == 6


@pytest.mark.parametrize(
    ("field", "given", "stored"),
    [
        ("ultralytics_config_dir", "  some/folder  ", "some/folder"),
        ("label_pool_dir", "\tpool/here\n", "pool/here"),
    ],
)
def test_folder_names_are_stripped(field: str, given: str, stored: str) -> None:
    """T-F-02 (section 3): ULTRALYTICS_CONFIG_DIR and LABEL_POOL_DIR are stripped."""
    assert getattr(make_settings(**{field: given}), field) == stored


@pytest.mark.parametrize(
    ("field", "variable"),
    [("ultralytics_config_dir", "ULTRALYTICS_CONFIG_DIR"), ("label_pool_dir", "LABEL_POOL_DIR")],
)
@pytest.mark.parametrize("empty_value", ["", "   "])
def test_an_empty_folder_name_is_refused(field: str, variable: str, empty_value: str) -> None:
    """T-F-02 (section 3): "<NAME> must name a folder"."""
    with pytest.raises(ValidationError) as caught:
        make_settings(**{field: empty_value})

    assert f"{variable} must name a folder" in "\n".join(messages_of(caught.value))


# ---------------------------------------------------------------------
# T-F-03: bounds (section 3)
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("field", "refused_value"),
    [
        ("detection_interval_seconds", 9),
        ("detection_interval_seconds", 3601),
        ("detector_threads", 0),
        ("detector_threads", 65),
        ("label_pool_max_mb", 9),
        ("label_pool_max_mb", 1_000_001),
        ("label_page_port", 1023),
        ("label_page_port", 65536),
        ("traffic_current_max_age_seconds", 59),
        ("traffic_current_max_age_seconds", 86401),
    ],
)
def test_a_value_outside_its_bounds_is_refused(field: str, refused_value: int) -> None:
    """T-F-03 (section 3): below or above each Field bound -> ValidationError."""
    with pytest.raises(ValidationError) as caught:
        make_settings(**{field: refused_value})

    assert [item["loc"] for item in caught.value.errors()] == [(field,)]


@pytest.mark.parametrize(
    ("field", "accepted_value"),
    [
        ("detection_interval_seconds", 10),
        ("detection_interval_seconds", 3600),
        ("detector_threads", 1),
        ("detector_threads", 64),
        ("label_pool_max_mb", 10),
        ("label_pool_max_mb", 1_000_000),
        ("label_page_port", 1024),
        ("label_page_port", 65535),
        ("traffic_current_max_age_seconds", 60),
        ("traffic_current_max_age_seconds", 86400),
    ],
)
def test_a_value_on_its_bound_is_accepted(field: str, accepted_value: int) -> None:
    """T-F-03 (section 3): each bound itself is accepted."""
    assert getattr(make_settings(**{field: accepted_value}), field) == accepted_value


@pytest.mark.parametrize("hours", [1, 2, 3, 4, 6, 8, 12, 24])
def test_label_pool_every_hours_accepts_the_divisors_of_24(hours: int) -> None:
    """T-F-03 (section 3): 1, 2, 3, 4, 6, 8, 12 and 24 are accepted."""
    assert make_settings(label_pool_every_hours=hours).label_pool_every_hours == hours


@pytest.mark.parametrize("hours", [5, 7, 0])
def test_label_pool_every_hours_refuses_other_values(hours: int) -> None:
    """T-F-03 (section 3): 5, 7 and 0 -> the fixed message naming the variable."""
    with pytest.raises(ValidationError) as caught:
        make_settings(label_pool_every_hours=hours)

    assert messages_of(caught.value) == [
        "Value error, LABEL_POOL_EVERY_HOURS must divide 24: 1, 2, 3, 4, 6, 8, 12 or 24"
    ]


# ---------------------------------------------------------------------
# T-F-04: the rules that involve two settings (section 3, SET-4)
# ---------------------------------------------------------------------
POOL_MESSAGE: str = (
    "LABEL_POOL_DIR must not be the same folder as IMAGE_STORAGE_DIR, inside it or around it"
)


@pytest.mark.parametrize("where", ["same", "inside", "around"])
def test_label_pool_dir_must_not_touch_image_storage_dir(tmp_path: Path, where: str) -> None:
    """T-F-04 (section 3, SET-4): equal, inside or around -> refused; the message names the
    variable and not the folder."""
    storage = tmp_path / "madeup_images"
    pool = {
        "same": storage,
        "inside": storage / "pool",
        "around": tmp_path,
    }[where]

    with pytest.raises(ValidationError) as caught:
        make_settings(image_storage_dir=str(storage), label_pool_dir=str(pool))

    messages = messages_of(caught.value)
    assert messages == [f"Value error, {POOL_MESSAGE}"]
    assert str(tmp_path) not in messages[0]
    assert "madeup_images" not in messages[0]


def test_a_label_pool_beside_the_image_folder_is_accepted(tmp_path: Path) -> None:
    """T-F-04 (section 3): two sibling folders are fine."""
    settings = make_settings(
        image_storage_dir=str(tmp_path / "images"), label_pool_dir=str(tmp_path / "pool")
    )

    assert settings.label_pool_path == (tmp_path / "pool").resolve()


def test_the_default_folders_are_accepted() -> None:
    """T-F-04 (section 3): the default pool is not inside the default image folder."""
    settings = make_settings()

    assert settings.label_pool_dir == "ml/data/raw/label_pool"
    assert settings.image_storage_dir == "backend/storage/images"


def test_label_page_port_equal_to_api_port_is_refused() -> None:
    """T-F-04 (section 3, SET-4): "LABEL_PAGE_PORT must differ from API_PORT", no value."""
    with pytest.raises(ValidationError) as caught:
        make_settings(api_port=8765, label_page_port=8765)

    messages = messages_of(caught.value)
    assert messages == ["Value error, LABEL_PAGE_PORT must differ from API_PORT"]
    assert "8765" not in messages[0]


def test_label_page_port_and_api_port_that_differ_are_accepted() -> None:
    """T-F-04 (section 3): different ports are fine."""
    settings = make_settings(api_port=8000, label_page_port=8001)

    assert (settings.api_port, settings.label_page_port) == (8000, 8001)


# ---------------------------------------------------------------------
# T-F-05: data_source_stamp (SET-6)
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("app_env", "demo_mode", "expected"),
    [
        ("test", False, "real"),
        ("development", False, "real"),
        ("development", True, "synthetic"),
    ],
)
def test_data_source_stamp_follows_the_database_mode(
    app_env: str, demo_mode: bool, expected: str
) -> None:
    """T-F-05 (SET-6): "synthetic" exactly when database_mode is "demo"."""
    settings = make_settings(app_env=app_env, demo_mode=demo_mode)

    # Rule (contract SET-6): the one place that turns the mode into a data_source.
    assert settings.data_source_stamp == expected


def test_data_source_stamp_is_real_in_test_mode_even_with_demo_mode() -> None:
    """T-F-05 (SET-6): APP_ENV=test wins over DEMO_MODE (database_mode "test")."""
    settings = make_settings(app_env="test", demo_mode=True)

    assert settings.database_mode == "test"
    assert settings.data_source_stamp == "real"


# ---------------------------------------------------------------------
# T-F-06: the four new properties
# ---------------------------------------------------------------------
def test_the_folder_properties_resolve_below_the_project_root() -> None:
    """T-F-06 (section 3): a relative value starts at PROJECT_ROOT."""
    settings = make_settings()

    assert (
        settings.ultralytics_config_path
        == (PROJECT_ROOT / "ml" / "data" / "interim" / "ultralytics").resolve()
    )
    assert (
        settings.label_pool_path == (PROJECT_ROOT / "ml" / "data" / "raw" / "label_pool").resolve()
    )
    assert settings.ultralytics_config_path.is_absolute()
    assert settings.label_pool_path.is_relative_to(PROJECT_ROOT)


def test_an_absolute_folder_value_is_kept(tmp_path: Path) -> None:
    """T-F-06 (section 3): an absolute value is used as it is (resolved)."""
    settings = make_settings(
        ultralytics_config_dir=str(tmp_path / "cfg"),
        label_pool_dir=str(tmp_path / "pool"),
        image_storage_dir=str(tmp_path / "images"),
    )

    assert settings.ultralytics_config_path == (tmp_path / "cfg").resolve()
    assert settings.label_pool_path == (tmp_path / "pool").resolve()


def test_label_pool_max_bytes_uses_one_million_bytes_per_mb() -> None:
    """T-F-06 (section 3): 2000 MB = 2000 * 1_000_000 bytes; 10 MB = 10_000_000."""
    assert make_settings().label_pool_max_bytes == 2000 * 1_000_000
    assert make_settings(label_pool_max_mb=10).label_pool_max_bytes == 10_000_000


def test_the_cv_settings_fixture_uses_tmp_folders(
    cv_settings: Settings, storage_root: Path, tmp_path: Path, yolo_config_dir: Path
) -> None:
    """TST5-6 (section 15.2): the fixture points every folder at tmp_path, in test mode."""
    assert cv_settings.app_env == "test"
    assert cv_settings.image_storage_path == storage_root.resolve()
    assert cv_settings.label_pool_path == (tmp_path / "pool").resolve()
    assert cv_settings.ultralytics_config_path == yolo_config_dir.resolve()
    assert cv_settings.http_max_retries == 2
    assert cv_settings.detection_enabled is False


def test_make_cv_settings_applies_overrides_on_the_same_base(
    make_cv_settings: object, tmp_path: Path, yolo_config_dir: Path
) -> None:
    """TST5-6 (section 15.2): an override changes one value; the folders stay in tmp_path."""
    settings = make_cv_settings(label_pool_every_hours=2)  # type: ignore[operator]

    assert settings.label_pool_every_hours == 2
    assert settings.label_pool_path == (tmp_path / "pool").resolve()
    assert settings.ultralytics_config_path == yolo_config_dir.resolve()


def test_pool_root_is_the_label_pool_folder_of_cv_settings(
    pool_root: Path, cv_settings: Settings
) -> None:
    """TST5-6 (section 15.2): pool_root exists, is empty and is LABEL_POOL_DIR."""
    assert pool_root.is_dir()
    assert list(pool_root.iterdir()) == []
    assert cv_settings.label_pool_path == pool_root.resolve()
