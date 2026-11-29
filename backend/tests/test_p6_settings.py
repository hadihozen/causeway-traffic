"""Tests of the four Phase 6 settings (Phase 6 contract section 3). No database.

What is checked:
- T-F-01: ".env.example" holds the four names once each, with the defaults of
  section 3, a comment line directly above each, in the places SET6-3 fixes,
  and nothing new between DEMO_MODEL_DIR and DEMO_MODE (SET6-1, SET6-2, SET6-3);
- T-F-02: defaults, types, field order and bounds; the freeze date; error
  messages name the variable, never the value (section 3, SET6-2);
- T-F-03: the seven existing observation settings and the two existing
  Little's Law settings keep their defaults.

Settings are built with "Settings(_env_file=None, ...)" after the variables
of this file were removed from the environment, so neither the owner's .env
nor the PowerShell window can change a result (TST6-1).
"""

from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import PROJECT_ROOT, Settings

ENV_EXAMPLE: Path = PROJECT_ROOT / ".env.example"

# The four new variables and their defaults in .env.example (section 3).
NEW_DEFAULTS_IN_ENV_EXAMPLE: dict[str, str] = {
    "OBS_ENTRY_ENABLED": "false",
    "OBS_LABEL_FREEZE_DATE": "",
    "LITTLES_LAW_QUEUE_WINDOW_MINUTES": "15",
    "LITTLES_LAW_MAX_CHANGE_FRACTION": "0.5",
}

# The existing observation and Little's Law settings (section 3, last paragraph).
EXISTING_DEFAULTS: dict[str, object] = {
    "obs_user_report_max_age_hours": 24,
    "obs_max_reports_per_day": 6,
    "obs_clock_skew_seconds": 120,
    "obs_consistency_window_minutes": 30,
    "obs_consistency_min_neighbours": 2,
    "obs_consistency_abs_minutes": 20,
    "obs_consistency_rel_fraction": 0.5,
    "littles_law_recency_minutes": 30,
    "throughput_min_period_seconds": 300,
}

# The ten computer-vision variables of Phase 5 (the only ones between
# DEMO_MODEL_DIR and DEMO_MODE).
CV_NAMES: tuple[str, ...] = (
    "DETECTION_ENABLED",
    "DETECTION_INTERVAL_SECONDS",
    "DETECTOR_THREADS",
    "ULTRALYTICS_CONFIG_DIR",
    "LABEL_POOL_ENABLED",
    "LABEL_POOL_DIR",
    "LABEL_POOL_MAX_MB",
    "LABEL_POOL_EVERY_HOURS",
    "LABEL_PAGE_PORT",
    "TRAFFIC_CURRENT_MAX_AGE_SECONDS",
)


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove every observation and Little's Law variable from the environment."""
    names = [*NEW_DEFAULTS_IN_ENV_EXAMPLE, *(name.upper() for name in EXISTING_DEFAULTS)]
    for name in names:
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)


def make_settings(**values: object) -> Settings:
    """Settings from the defaults plus these values; no .env file is read."""
    return Settings(_env_file=None, **values)  # type: ignore[arg-type]


def env_example_lines() -> list[str]:
    """The lines of .env.example."""
    return ENV_EXAMPLE.read_text(encoding="utf-8").splitlines()


def line_index(lines: list[str], name: str) -> int:
    """The index of the one line that sets this variable (fails unless exactly one)."""
    found = [index for index, line in enumerate(lines) if line.startswith(f"{name}=")]
    assert len(found) == 1, f"{name} is set {len(found)} times in .env.example"
    return found[0]


# ---------------------------------------------------------------------
# T-F-01: .env.example
# ---------------------------------------------------------------------
@pytest.mark.parametrize(("name", "default"), list(NEW_DEFAULTS_IN_ENV_EXAMPLE.items()))
def test_each_new_variable_is_in_env_example_once_with_its_default(name: str, default: str) -> None:
    """T-F-01 (SET6-1): the name is set once, with the default of section 3."""
    lines = env_example_lines()

    # Rule (contract SET6-1): every new name is in .env.example with the default.
    index = line_index(lines, name)

    assert lines[index] == f"{name}={default}"


@pytest.mark.parametrize("name", list(NEW_DEFAULTS_IN_ENV_EXAMPLE))
def test_a_plain_ascii_comment_line_stands_directly_above_each_new_variable(name: str) -> None:
    """T-F-01 (SET6-1): the line above is "# " and more than 20 ASCII characters."""
    lines = env_example_lines()
    index = line_index(lines, name)

    # Rule (contract SET6-1): one comment line directly above each variable.
    comment = lines[index - 1]

    assert comment.startswith("# ")
    assert len(comment) - 2 > 20
    assert comment.isascii()


def test_the_observation_variables_follow_the_consistency_fraction_in_two_line_steps() -> None:
    """T-F-01 (SET6-3): OBS_ENTRY_ENABLED and OBS_LABEL_FREEZE_DATE close the section."""
    lines = env_example_lines()
    anchor = line_index(lines, "OBS_CONSISTENCY_REL_FRACTION")

    # Rule (contract SET6-3): placed directly after OBS_CONSISTENCY_REL_FRACTION, in order.
    entry = line_index(lines, "OBS_ENTRY_ENABLED")
    freeze = line_index(lines, "OBS_LABEL_FREEZE_DATE")

    assert entry == anchor + 2
    assert freeze == anchor + 4


def test_the_littles_law_variables_follow_the_minimum_period_in_two_line_steps() -> None:
    """T-F-01 (SET6-3): the two new Little's Law variables close their section."""
    lines = env_example_lines()
    anchor = line_index(lines, "THROUGHPUT_MIN_PERIOD_SECONDS")

    # Rule (contract SET6-3): placed directly after THROUGHPUT_MIN_PERIOD_SECONDS, in order.
    window = line_index(lines, "LITTLES_LAW_QUEUE_WINDOW_MINUTES")
    fraction = line_index(lines, "LITTLES_LAW_MAX_CHANGE_FRACTION")

    assert window == anchor + 2
    assert fraction == anchor + 4


def test_the_littles_law_section_header_names_the_dataset_builder() -> None:
    """T-F-01 (SET6-3): the header says "(used by the dataset builder; Phase 6)"."""
    lines = env_example_lines()

    # Rule (contract SET6-3): the section header was renamed.
    headers = [line for line in lines if line.startswith("# Little's Law estimate (")]

    assert headers == ["# Little's Law estimate (used by the dataset builder; Phase 6)"]
    assert "# Little's Law estimate (used by the worker)" not in lines


def test_nothing_new_lies_between_demo_model_dir_and_demo_mode() -> None:
    """T-F-01 (SET6-3): only the ten Phase 5 variables stand between the two."""
    lines = env_example_lines()
    start = line_index(lines, "DEMO_MODEL_DIR")
    stop = line_index(lines, "DEMO_MODE")

    # Rule (contract SET6-3): nothing may be added between DEMO_MODEL_DIR and DEMO_MODE.
    between = [
        line.split("=", 1)[0]
        for line in lines[start + 1 : stop]
        if line and not line.startswith("#") and "=" in line
    ]

    assert tuple(between) == CV_NAMES


@pytest.mark.parametrize(
    "name",
    ["OBS_ENTRY_ENABLED", "LITTLES_LAW_QUEUE_WINDOW_MINUTES", "LITTLES_LAW_MAX_CHANGE_FRACTION"],
)
def test_the_comment_of_a_chosen_value_calls_it_a_starting_value(name: str) -> None:
    """T-F-01 (SET6-2): the comment line says "starting value"."""
    lines = env_example_lines()
    index = line_index(lines, name)

    # Rule (contract SET6-2): starting values are conventions and each comment says so.
    comment = lines[index - 1]

    assert "starting value" in comment


# ---------------------------------------------------------------------
# T-F-02: defaults, types, order, bounds
# ---------------------------------------------------------------------
def test_the_four_fields_have_the_defaults_and_types_of_section_3() -> None:
    """T-F-02 (section 3): False, None, 15 and 0.5 with the types bool, None, int, float."""
    # Rule (contract SET6-1): the defaults of the table in section 3.
    settings = make_settings()

    assert settings.obs_entry_enabled is False
    assert settings.obs_label_freeze_date is None
    assert settings.littles_law_queue_window_minutes == 15
    assert type(settings.littles_law_queue_window_minutes) is int
    assert settings.littles_law_max_change_fraction == 0.5
    assert type(settings.littles_law_max_change_fraction) is float


def test_the_new_fields_follow_their_anchors_in_settings() -> None:
    """T-F-02 (SET6-3): field order in Settings."""
    # Rule (contract SET6-3): the fields go directly after their anchors.
    fields = list(Settings.model_fields)

    anchor = fields.index("obs_consistency_rel_fraction")
    assert fields[anchor + 1 : anchor + 3] == ["obs_entry_enabled", "obs_label_freeze_date"]
    anchor = fields.index("throughput_min_period_seconds")
    assert fields[anchor + 1 : anchor + 3] == [
        "littles_law_queue_window_minutes",
        "littles_law_max_change_fraction",
    ]


@pytest.mark.parametrize("value", [5, 120])
def test_the_queue_window_accepts_its_bounds(value: int) -> None:
    """T-F-02 (section 3): 5 and 120 are accepted."""
    # Rule (contract section 3): Field(ge=5, le=120).
    settings = make_settings(littles_law_queue_window_minutes=value)

    assert settings.littles_law_queue_window_minutes == value


@pytest.mark.parametrize("value", [4, 121])
def test_the_queue_window_refuses_values_outside_its_bounds(value: int) -> None:
    """T-F-02 (section 3, SET6-2): 4 and 121 are refused; the field is named."""
    # Rule (contract section 3): Field(ge=5, le=120).
    with pytest.raises(ValidationError) as caught:
        make_settings(littles_law_queue_window_minutes=value)

    locations = [item["loc"] for item in caught.value.errors()]
    assert locations == [("littles_law_queue_window_minutes",)]


@pytest.mark.parametrize("value", [0, 10.01])
def test_the_change_fraction_refuses_values_outside_its_bounds(value: float) -> None:
    """T-F-02 (section 3): 0 and 10.01 are refused (gt=0, le=10)."""
    # Rule (contract section 3): Field(gt=0, le=10).
    with pytest.raises(ValidationError) as caught:
        make_settings(littles_law_max_change_fraction=value)

    locations = [item["loc"] for item in caught.value.errors()]
    assert locations == [("littles_law_max_change_fraction",)]


@pytest.mark.parametrize("value", [0.01, 10.0])
def test_the_change_fraction_accepts_values_inside_its_bounds(value: float) -> None:
    """T-F-02 (section 3): a small positive value and exactly 10 are accepted."""
    # Rule (contract section 3): Field(gt=0, le=10).
    settings = make_settings(littles_law_max_change_fraction=value)

    assert settings.littles_law_max_change_fraction == value


def test_the_freeze_date_parses_an_iso_date_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T-F-02 (section 3): OBS_LABEL_FREEZE_DATE=2027-03-31 gives date(2027, 3, 31)."""
    monkeypatch.setenv("OBS_LABEL_FREEZE_DATE", "2027-03-31")

    # Rule (contract section 3): obs_label_freeze_date is a pydantic date.
    settings = make_settings()

    assert settings.obs_label_freeze_date == date(2027, 3, 31)


def test_an_empty_freeze_date_in_an_env_file_means_not_set(tmp_path: Path) -> None:
    """T-F-02 (section 3): "OBS_LABEL_FREEZE_DATE=" (empty) gives None (env_ignore_empty)."""
    env_file = tmp_path / "made_up.env"
    env_file.write_text("OBS_LABEL_FREEZE_DATE=\nOBS_ENTRY_ENABLED=true\n", encoding="utf-8")

    # Rule (contract section 3): an empty value is "not set".
    settings = Settings(_env_file=env_file)  # type: ignore[call-arg]

    assert settings.obs_label_freeze_date is None
    assert settings.obs_entry_enabled is True


def test_an_empty_freeze_date_in_the_environment_means_not_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T-F-02 (section 3): an empty environment value also gives None."""
    monkeypatch.setenv("OBS_LABEL_FREEZE_DATE", "")

    # Rule (contract section 3): env_ignore_empty.
    settings = make_settings()

    assert settings.obs_label_freeze_date is None


def test_a_bad_freeze_date_names_the_variable_and_not_the_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T-F-02 (SET6-2): a refused value is not repeated in the message; the field is named."""
    madeup_bad_date = "2027-13-45"  # made-up test input
    monkeypatch.setenv("OBS_LABEL_FREEZE_DATE", madeup_bad_date)

    # Rule (contract SET6-2): a message names the variable and never repeats the value.
    with pytest.raises(ValidationError) as caught:
        make_settings()

    text = str(caught.value)
    assert "obs_label_freeze_date" in text
    assert madeup_bad_date not in text


def test_a_refused_window_message_does_not_repeat_the_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T-F-02 (SET6-2): LITTLES_LAW_QUEUE_WINDOW_MINUTES=777 -> named, 777 not shown."""
    monkeypatch.setenv("LITTLES_LAW_QUEUE_WINDOW_MINUTES", "777")

    # Rule (contract SET6-2): a message names the variable and never repeats the value.
    with pytest.raises(ValidationError) as caught:
        make_settings()

    text = str(caught.value)
    assert "littles_law_queue_window_minutes" in text
    assert "777" not in text


def test_obs_entry_enabled_reads_true_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T-F-02 (section 3): OBS_ENTRY_ENABLED=true opens entry (pydantic bool)."""
    monkeypatch.setenv("OBS_ENTRY_ENABLED", "true")

    # Rule (contract section 3): obs_entry_enabled is a pydantic bool.
    settings = make_settings()

    assert settings.obs_entry_enabled is True


# ---------------------------------------------------------------------
# T-F-03: the existing settings keep their defaults
# ---------------------------------------------------------------------
@pytest.mark.parametrize(("field", "default"), list(EXISTING_DEFAULTS.items()))
def test_an_existing_observation_or_littles_law_setting_keeps_its_default(
    field: str, default: object
) -> None:
    """T-F-03 (section 3): the seven observation and two Little's Law defaults stay."""
    # Rule (contract section 3): the existing settings keep their names, types and defaults.
    settings = make_settings()

    value = getattr(settings, field)
    assert value == default
    assert type(value) is type(default)


@pytest.mark.parametrize(("field", "default"), list(EXISTING_DEFAULTS.items()))
def test_an_existing_setting_keeps_its_default_in_env_example(field: str, default: object) -> None:
    """T-F-03 (SET6-1): .env.example still sets the same default for the existing names."""
    lines = env_example_lines()

    # Rule (contract section 3): the existing values do not change.
    index = line_index(lines, field.upper())

    assert lines[index] == f"{field.upper()}={default}"
