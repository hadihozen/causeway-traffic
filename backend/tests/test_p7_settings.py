"""Tests of the six Phase 7 settings (Phase 7 contract section 3). No database.

What is checked:
- P7F-01: ".env.example" holds the six names once each, with the defaults of
  section 3, and a plain ASCII comment line directly above each that calls
  the number a starting value (SET7-1, SET7-2);
- P7F-02: the section follows "DEMO_MODE=false" and its blank line, is exactly
  the block of section 3, and nothing new lies between DEMO_MODEL_DIR and
  DEMO_MODE (SET7-3);
- P7F-03: the six fields follow demo_mode in Settings, in table order, with
  the defaults and types of section 3 (SET7-1, SET7-3);
- P7F-04: each bound is accepted and the value one beyond is refused with a
  message that names the variable and never repeats the value (SET7-2);
- P7F-05: an environment variable sets each field.

Settings are built with "Settings(_env_file=None, ...)" after the six
variables were removed from the environment (TST7-1), so neither the owner's
.env nor the PowerShell window can change a result.
"""

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import PROJECT_ROOT, Settings
from tests.forecast_fixtures import P7_ENV_NAMES

ENV_EXAMPLE: Path = PROJECT_ROOT / ".env.example"

# The six variables, their fields, defaults in .env.example and in Settings (section 3).
SECTION_3: tuple[tuple[str, str, str, object, type], ...] = (
    ("FORECAST_ENABLED", "forecast_enabled", "false", False, bool),
    ("FORECAST_INTERVAL_SECONDS", "forecast_interval_seconds", "60", 60, int),
    ("FORECAST_SETTLE_SECONDS", "forecast_settle_seconds", "120", 120, int),
    ("FORECAST_THREADS", "forecast_threads", "2", 2, int),
    ("TRAINING_THREADS", "training_threads", "4", 4, int),
    ("PREDICTIONS_MAX_AGE_SECONDS", "predictions_max_age_seconds", "900", 900, int),
)

# (field, lowest accepted, highest accepted) of section 3.
BOUNDS: tuple[tuple[str, int, int], ...] = (
    ("forecast_interval_seconds", 10, 180),
    ("forecast_settle_seconds", 0, 240),
    ("forecast_threads", 1, 16),
    ("training_threads", 1, 16),
    ("predictions_max_age_seconds", 60, 86400),
)

# The block of section 3, typed from the contract.
EXPECTED_BLOCK: tuple[str, ...] = (
    "# ---------------------------------------------------------------------",
    "# Forecasting (used by the worker, the ML scripts and the API, Phase 7)",
    "# ---------------------------------------------------------------------",
    "# Every number in this section is a starting value chosen for this",
    "# project, a convention and not a finding. The model settings themselves",
    "# (trees, layers, thresholds, calibration) are not here: they belong to a",
    "# registered model version and are saved in its artifact.",
    "#",
    "# Runs the forecast job in the collector worker: true or false. Leave false until a "
    "forecaster has been trained, evaluated in the final run, registered and activated (see "
    "ml/training/README.md). With true and no serving forecaster the job writes nothing and "
    "says so. false is a deliberate starting value.",
    "FORECAST_ENABLED=false",
    "# Seconds between two runs of the forecast job (10 to 180; together with "
    "FORECAST_SETTLE_SECONDS at most 300). Each run forecasts at most once per finished "
    "5-minute bucket, so most runs do nothing. 60 equals the image poll; a starting value, not "
    "a finding.",
    "FORECAST_INTERVAL_SECONDS=60",
    "# Seconds to wait after a 5-minute bucket ends before it is forecast from (0 to 240; "
    "together with FORECAST_INTERVAL_SECONDS at most 300), so that its frames have been fetched "
    "and analysed. 120 is a starting value, not a finding.",
    "FORECAST_SETTLE_SECONDS=120",
    "# PyTorch threads used for forecasts in a process WITHOUT the detector (the demonstration "
    "worker and the benchmark) (1 to 16). The collector worker never changes the detector's "
    "thread count. 2 is a starting value, not a finding.",
    "FORECAST_THREADS=2",
    "# Threads used by the training command for the Random Forest and the LSTM (1 to 16). The "
    "same number gives the same LSTM weights, so it is saved in every artifact. 4 is a starting "
    "value, not a finding.",
    "TRAINING_THREADS=4",
    "# Seconds after which the newest stored forecast of a checkpoint and direction is too old "
    "to be shown as current by GET /api/v1/predictions (60 to 86400). 900 = 15 minutes, the "
    "stale-frame cap of ml_plan section 11; a starting value, not a finding.",
    "PREDICTIONS_MAX_AGE_SECONDS=900",
)


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove the six Phase 7 variables from the environment (TST7-1)."""
    for name in P7_ENV_NAMES:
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
# P7F-01: .env.example names, defaults and comments
# ---------------------------------------------------------------------
def test_the_fixture_name_list_is_the_six_variables_of_section_3() -> None:
    """P7F-01 (SET7-1): P7_ENV_NAMES are exactly the six names, in table order."""
    # Rule (contract SET7-1): the six names below are the only new settings of Phase 7.
    names = P7_ENV_NAMES

    assert names == tuple(item[0] for item in SECTION_3)


@pytest.mark.parametrize(("name", "default"), [(item[0], item[2]) for item in SECTION_3])
def test_each_new_variable_is_in_env_example_once_with_its_default(name: str, default: str) -> None:
    """P7F-01 (SET7-1): the name is set once, with the default of section 3."""
    lines = env_example_lines()

    # Rule (contract SET7-1): every new name is in .env.example with the same default.
    index = line_index(lines, name)

    assert lines[index] == f"{name}={default}"


@pytest.mark.parametrize("name", P7_ENV_NAMES)
def test_a_plain_ascii_comment_calling_it_a_starting_value_stands_above_each(name: str) -> None:
    """P7F-01 (SET7-2): the line above is an ASCII comment that says "starting value"."""
    lines = env_example_lines()
    index = line_index(lines, name)

    # Rule (contract SET7-2): starting values are conventions; each comment line says so.
    comment = lines[index - 1]

    assert comment.startswith("# ")
    assert comment.isascii()
    assert "starting value" in comment
    assert all(ord(char) >= 32 for char in comment)


# ---------------------------------------------------------------------
# P7F-02: placement in .env.example
# ---------------------------------------------------------------------
def test_the_forecasting_section_follows_demo_mode_and_its_blank_line() -> None:
    """P7F-02 (SET7-3): "DEMO_MODE=false", one blank line, then the section header."""
    lines = env_example_lines()
    demo_mode = line_index(lines, "DEMO_MODE")

    # Rule (contract SET7-3): the new section is inserted directly after DEMO_MODE=false.
    following = lines[demo_mode + 1 : demo_mode + 1 + 1 + len(EXPECTED_BLOCK)]

    assert lines[demo_mode] == "DEMO_MODE=false"
    assert following[0] == ""
    assert tuple(following[1:]) == EXPECTED_BLOCK


def test_the_pgadmin_section_comes_after_the_forecasting_section() -> None:
    """P7F-02 (SET7-3): the block ends before the pgAdmin section header."""
    lines = env_example_lines()
    last = line_index(lines, "PREDICTIONS_MAX_AGE_SECONDS")

    # Rule (contract SET7-3): the section lies before the pgAdmin section header.
    after = lines[last + 1 : last + 4]

    assert after[0] == ""
    assert after[1].startswith("# ----")
    assert after[2].startswith("# pgAdmin container")


def test_nothing_new_lies_between_demo_model_dir_and_demo_mode() -> None:
    """P7F-02 (SET7-3): none of the six names is set between DEMO_MODEL_DIR and DEMO_MODE."""
    lines = env_example_lines()
    start = line_index(lines, "DEMO_MODEL_DIR")
    stop = line_index(lines, "DEMO_MODE")

    # Rule (contract SET7-3): nothing may be added between DEMO_MODEL_DIR and DEMO_MODE.
    between = lines[start:stop]

    for name in P7_ENV_NAMES:
        assert not any(line.startswith(f"{name}=") for line in between), name
    assert not any("Forecasting" in line for line in between)


# ---------------------------------------------------------------------
# P7F-03: the Settings fields
# ---------------------------------------------------------------------
def test_the_six_fields_follow_demo_mode_in_table_order() -> None:
    """P7F-03 (SET7-3): demo_mode, then the six fields of section 3, in that order."""
    names = list(Settings.model_fields)

    # Rule (contract SET7-3): the six fields go directly after demo_mode, in table order.
    start = names.index("demo_mode")

    assert names[start + 1 : start + 7] == [item[1] for item in SECTION_3]


@pytest.mark.parametrize(
    ("field", "default", "kind"), [(item[1], item[3], item[4]) for item in SECTION_3]
)
def test_each_field_has_the_default_and_type_of_section_3(
    field: str, default: object, kind: type
) -> None:
    """P7F-03 (SET7-1): the default equals .env.example's and the annotation is the type."""
    # Rule (contract SET7-1): the same default in .env.example and in Settings.
    settings = make_settings()

    value = getattr(settings, field)
    assert value == default
    assert type(value) is kind
    assert Settings.model_fields[field].annotation is kind


# ---------------------------------------------------------------------
# P7F-04: bounds and messages
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("field", "value"),
    [(field, low) for field, low, _ in BOUNDS] + [(field, high) for field, _, high in BOUNDS],
)
def test_each_bound_is_accepted(field: str, value: int) -> None:
    """P7F-04 (section 3): the lowest and the highest allowed value are accepted."""
    # Rule (contract section 3): Field(ge=..., le=...) bounds include the bound itself.
    settings = make_settings(**{field: value})

    assert getattr(settings, field) == value


@pytest.mark.parametrize(
    ("field", "value", "error_type"),
    [(field, low - 1, "greater_than_equal") for field, low, _ in BOUNDS]
    + [(field, high + 1, "less_than_equal") for field, _, high in BOUNDS],
)
def test_one_beyond_a_bound_is_refused_naming_the_variable_not_the_value(
    field: str, value: int, error_type: str
) -> None:
    """P7F-04 (SET7-2): the message names the variable and never repeats the value."""
    # Rule (contract SET7-2): every validation message names the VARIABLE, never the value.
    with pytest.raises(ValidationError) as caught:
        make_settings(**{field: value})

    errors = caught.value.errors()
    assert len(errors) == 1
    assert errors[0]["loc"] == (field,)
    assert errors[0]["type"] == error_type
    text = str(caught.value)
    assert field in text
    assert "input_value" not in text


def test_a_refused_age_from_the_environment_does_not_repeat_the_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P7F-04 (SET7-2): a distinctive refused value (98765) never appears in the message."""
    monkeypatch.setenv("PREDICTIONS_MAX_AGE_SECONDS", "98765")

    # Rule (contract SET7-2): hide_input_in_errors keeps the value out of the message.
    with pytest.raises(ValidationError) as caught:
        make_settings()

    text = str(caught.value)
    assert "predictions_max_age_seconds" in text
    assert "98765" not in text


def test_a_word_for_forecast_enabled_is_refused_without_repeating_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P7F-04 (SET7-2): FORECAST_ENABLED is a pydantic bool; a made-up word is refused."""
    monkeypatch.setenv("FORECAST_ENABLED", "madeupword")

    # Rule (contract section 3): FORECAST_ENABLED is validated as a pydantic bool.
    with pytest.raises(ValidationError) as caught:
        make_settings()

    text = str(caught.value)
    assert "forecast_enabled" in text
    assert "madeupword" not in text


# ---------------------------------------------------------------------
# P7F-05: the environment sets each field
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("name", "field", "text", "expected"),
    [
        ("FORECAST_ENABLED", "forecast_enabled", "true", True),
        ("FORECAST_INTERVAL_SECONDS", "forecast_interval_seconds", "120", 120),
        ("FORECAST_SETTLE_SECONDS", "forecast_settle_seconds", "45", 45),
        ("FORECAST_THREADS", "forecast_threads", "3", 3),
        ("TRAINING_THREADS", "training_threads", "8", 8),
        ("PREDICTIONS_MAX_AGE_SECONDS", "predictions_max_age_seconds", "1800", 1800),
    ],
)
def test_an_environment_variable_sets_each_field(
    monkeypatch: pytest.MonkeyPatch, name: str, field: str, text: str, expected: object
) -> None:
    """P7F-05 (SET7-1): the variable of .env.example is the one Settings reads."""
    monkeypatch.setenv(name, text)

    # Rule (contract SET7-1): the name in .env.example and the Settings field are one setting.
    settings = make_settings()

    assert getattr(settings, field) == expected


# ---------------------------------------------------------------------
# Review fix: the interval and the settle time together fit in one bucket (CYC-2, JOB-5)
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("interval", "settle"), [(180, 120), (60, 240), (10, 240), (150, 150), (60, 120)]
)
def test_an_interval_and_settle_time_within_one_bucket_are_accepted(
    interval: int, settle: int
) -> None:
    """Review fix: interval + settle <= 300 s, so every bucket gets a run after its waiting
    deadline (anchor + 300 + 2 x settle) and before the next bucket takes over."""
    settings = make_settings(forecast_interval_seconds=interval, forecast_settle_seconds=settle)

    assert settings.forecast_interval_seconds + settings.forecast_settle_seconds <= 300


@pytest.mark.parametrize(("interval", "settle"), [(180, 121), (61, 240), (180, 240)])
def test_an_interval_and_settle_time_beyond_one_bucket_are_refused(
    interval: int, settle: int
) -> None:
    """Review fix (SET7-2): the message names both variables and never repeats a value."""
    with pytest.raises(ValidationError) as caught:
        make_settings(forecast_interval_seconds=interval, forecast_settle_seconds=settle)

    text = str(caught.value)
    assert "FORECAST_INTERVAL_SECONDS plus FORECAST_SETTLE_SECONDS must be at most 300" in text
    assert "input_value" not in text
