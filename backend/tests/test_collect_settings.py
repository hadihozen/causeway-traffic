"""Tests of the ten settings that Phase 4 added (app/core/config.py). No database.

What is checked (Phase 4 contract, section 3):
- each new setting has the documented default (SET-1);
- ".env.example" holds each new name once, with a comment line directly above
  it and the same default (SET-1, SET-2);
- HTTP_USER_AGENT refuses anything that could identify a person or a place;
- IMAGE_DOWNLOAD_HOSTS accepts plain host names only;
- NAGER_API_VERSION is tidied and limited to its three values;
- the number settings refuse values outside their bounds;
- the rule "lta_datamall needs a key" is NOT a settings rule (SET-4).

How a test builds its settings: "Settings(_env_file=None, name=value, ...)".
"_env_file=None" switches the ".env" file off, and the fixture below removes
the collector variables from the process environment. So neither the owner's
".env" nor the PowerShell window can change a result here.

The expected values are typed from the contract, not imported from the code.
"""

import re
from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import PROJECT_ROOT, Settings
from tests.collection_fixtures import COLLECTOR_ENV_NAMES

ENV_EXAMPLE: Path = PROJECT_ROOT / ".env.example"

# The ten new variables and their defaults, as the contract writes them in
# ".env.example" (section 3).
NEW_VARIABLES: dict[str, str] = {
    "HTTP_USER_AGENT": "traffic-collector/0.1",
    "NAGER_API_VERSION": "both",
    "IMAGE_DOWNLOAD_HOSTS": "images.data.gov.sg",
    "IMAGE_MAX_BYTES": "5000000",
    "IMAGE_MAX_PIXELS": "8294400",
    "BACKFILL_START_DATE": "2024-01-01",
    "BACKFILL_PAUSE_SECONDS": "5",
    "HEALTH_IMAGES_STALE_SECONDS": "900",
    "HEALTH_WEATHER_STALE_SECONDS": "2700",
    "HEALTH_HOLIDAYS_STALE_SECONDS": "259200",
}

# The seven variables that follow HTTP_MAX_RETRIES, in the order of the contract.
COLLECTION_SECTION_ORDER: list[str] = [
    "HTTP_MAX_RETRIES",
    "HTTP_USER_AGENT",
    "NAGER_API_VERSION",
    "IMAGE_DOWNLOAD_HOSTS",
    "IMAGE_MAX_BYTES",
    "IMAGE_MAX_PIXELS",
    "BACKFILL_START_DATE",
    "BACKFILL_PAUSE_SECONDS",
]


@pytest.fixture(autouse=True)
def clean_collector_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove the collector variables from the environment for every test here (TST-9).

    APP_ENV, DEMO_MODE and the database URLs are left alone.
    """
    for name in COLLECTOR_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)


def make_settings(**values: object) -> Settings:
    """Build settings from the defaults plus the given values; the .env file is not read."""
    return Settings(_env_file=None, **values)


def env_example_lines() -> list[str]:
    """Return the lines of .env.example."""
    return ENV_EXAMPLE.read_text(encoding="utf-8").splitlines()


def line_index(lines: list[str], name: str) -> int:
    """Return the index of the one line that sets this variable in .env.example."""
    found = [index for index, line in enumerate(lines) if line.startswith(name + "=")]
    assert len(found) == 1, f"{name} must be set on exactly one line, found {len(found)}"
    return found[0]


# ---------------------------------------------------------------------
# T-F-01: defaults
# ---------------------------------------------------------------------
def test_each_new_setting_has_the_documented_default() -> None:
    """T-F-01 (contract SET-1): the ten defaults of section 3."""
    # Rule (contract SET-1): a new setting has the same default in Settings and .env.example.
    settings = make_settings()

    assert settings.http_user_agent == "traffic-collector/0.1"
    assert settings.nager_api_version == "both"
    assert settings.image_download_hosts == "images.data.gov.sg"
    assert settings.image_max_bytes == 5_000_000
    assert settings.image_max_pixels == 8_294_400
    assert settings.backfill_start_date == date(2024, 1, 1)
    assert settings.backfill_pause_seconds == 5.0
    assert settings.health_images_stale_seconds == 900
    assert settings.health_weather_stale_seconds == 2700
    assert settings.health_holidays_stale_seconds == 259_200


def test_new_settings_have_the_documented_types() -> None:
    """T-F-01 (contract section 3): the pause is a float, the start day a date, sizes are ints."""
    settings = make_settings()

    assert type(settings.backfill_pause_seconds) is float
    assert type(settings.backfill_start_date) is date
    assert type(settings.image_max_bytes) is int
    assert type(settings.image_max_pixels) is int
    assert type(settings.image_download_hosts) is str
    assert type(settings.health_images_stale_seconds) is int


def test_default_image_download_hosts_list_is_the_one_documented_host() -> None:
    """T-F-01 (contract section 3): the list property of the default value."""
    assert make_settings().image_download_hosts_list == ["images.data.gov.sg"]


def test_existing_collector_settings_keep_their_defaults() -> None:
    """Contract SET-3: the settings that existed before Phase 4 are unchanged."""
    settings = make_settings()

    assert settings.lta_account_key.get_secret_value() == ""
    assert settings.data_gov_sg_api_key.get_secret_value() == ""
    assert settings.traffic_image_source == "datagovsg"
    assert settings.collection_interval_seconds == 60
    assert settings.weather_interval_seconds == 900
    assert settings.holiday_sync_hour_utc == 18
    assert settings.http_timeout_seconds == 20
    assert settings.http_max_retries == 3
    assert settings.image_storage_dir == "backend/storage/images"
    assert settings.image_retention_hours == 72


def test_an_environment_variable_sets_a_new_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    """Contract SET-1: the new names are read from the environment like every other setting."""
    monkeypatch.setenv("IMAGE_MAX_BYTES", "2048")
    monkeypatch.setenv("BACKFILL_START_DATE", "2025-06-30")
    monkeypatch.setenv("HEALTH_WEATHER_STALE_SECONDS", "61")

    settings = make_settings()

    assert settings.image_max_bytes == 2048
    assert settings.backfill_start_date == date(2025, 6, 30)
    assert settings.health_weather_stale_seconds == 61


# ---------------------------------------------------------------------
# T-F-02: .env.example
# ---------------------------------------------------------------------
@pytest.mark.parametrize(("name", "default"), sorted(NEW_VARIABLES.items()))
def test_env_example_holds_each_new_name_once_with_its_default(name: str, default: str) -> None:
    """T-F-02 (contract SET-1): one line per new variable, holding the default value."""
    lines = env_example_lines()

    index = line_index(lines, name)

    assert lines[index] == f"{name}={default}"


@pytest.mark.parametrize("name", sorted(NEW_VARIABLES))
def test_env_example_has_a_comment_line_directly_above_each_new_name(name: str) -> None:
    """T-F-02 (contract section 3): one comment line directly above each variable."""
    lines = env_example_lines()

    above = lines[line_index(lines, name) - 1]

    assert above.startswith("# "), f"the line above {name} is not a comment line"
    assert len(above) > len("# ") + 20, f"the comment above {name} says almost nothing"
    assert above.isascii(), f"the comment above {name} is not plain ASCII"


def test_env_example_puts_the_seven_collection_variables_after_http_max_retries() -> None:
    """T-F-02 (contract section 3): seven new lines at the end of the collection section."""
    lines = env_example_lines()

    indexes = [line_index(lines, name) for name in COLLECTION_SECTION_ORDER]

    # Each variable takes two lines (its comment and itself), in this order.
    assert indexes == [indexes[0] + 2 * step for step in range(len(COLLECTION_SECTION_ORDER))]


def test_env_example_has_the_health_section_after_the_collection_section() -> None:
    """T-F-02 (contract section 3): the three thresholds are in a section of their own."""
    lines = env_example_lines()
    header = "# External API health (used by the API, Phase 4)"

    assert lines.count(header) == 1
    header_index = lines.index(header)
    assert header_index > line_index(lines, "BACKFILL_PAUSE_SECONDS")
    health_indexes = [
        line_index(lines, "HEALTH_IMAGES_STALE_SECONDS"),
        line_index(lines, "HEALTH_WEATHER_STALE_SECONDS"),
        line_index(lines, "HEALTH_HOLIDAYS_STALE_SECONDS"),
    ]
    assert health_indexes == sorted(health_indexes)
    assert health_indexes[0] > header_index
    # Nothing else is set between the header and the last threshold.
    between = lines[header_index : health_indexes[-1] + 1]
    set_names = [line.split("=", 1)[0] for line in between if re.match(r"^[A-Z][A-Z0-9_]*=", line)]
    assert set_names == [
        "HEALTH_IMAGES_STALE_SECONDS",
        "HEALTH_WEATHER_STALE_SECONDS",
        "HEALTH_HOLIDAYS_STALE_SECONDS",
    ]


def test_env_example_says_that_starting_values_are_not_findings() -> None:
    """T-F-02 (contract SET-2): a starting value is called a convention, not a finding."""
    lines = env_example_lines()

    for name in ("IMAGE_MAX_BYTES", "IMAGE_MAX_PIXELS", "BACKFILL_PAUSE_SECONDS"):
        comment = lines[line_index(lines, name) - 1]
        assert "starting value, not a finding" in comment, name
    assert "starting value" in lines[line_index(lines, "BACKFILL_START_DATE") - 1]
    header_index = lines.index("# External API health (used by the API, Phase 4)")
    section_text = " ".join(lines[header_index : line_index(lines, "HEALTH_IMAGES_STALE_SECONDS")])
    assert "conventions" in section_text
    assert "not findings" in section_text


def test_env_example_user_agent_comment_warns_against_personal_details() -> None:
    """T-F-02 (contract section 3, hard rule 5): the comment says what must not be put there."""
    lines = env_example_lines()

    comment = lines[line_index(lines, "HTTP_USER_AGENT") - 1]

    assert "generic client name" in comment
    assert "e-mail address" in comment


# ---------------------------------------------------------------------
# T-F-03: HTTP_USER_AGENT
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "refused_value",
    [
        "someone@example.org",  # an e-mail address
        "collector (someone@example.org)",  # an e-mail address inside a client name
        "http://client.example.org/info",  # a URL
        "client.example.org:8080",  # a host with a port
        "_collector",  # does not start with a letter or a digit
        "c" * 101,  # one character too long
    ],
)
def test_user_agent_refuses_a_value_that_is_not_a_plain_client_name(refused_value: str) -> None:
    """T-F-03 (contract section 3): no e-mail address, no URL; the value is not echoed."""
    # Rule (contract section 3): the message names the VARIABLE and never the value.
    with pytest.raises(ValidationError) as caught:
        make_settings(http_user_agent=refused_value)

    message = str(caught.value)
    assert "HTTP_USER_AGENT" in message
    # No assert message here: pytest would print the refused value itself.
    assert (refused_value in message) is False


@pytest.mark.parametrize("empty_value", ["", "   "])
def test_user_agent_refuses_an_empty_text(empty_value: str) -> None:
    """T-F-03 (contract section 3; integration note I-6): an empty text given directly."""
    with pytest.raises(ValidationError) as caught:
        make_settings(http_user_agent=empty_value)

    assert "HTTP_USER_AGENT" in str(caught.value)


def test_user_agent_is_stripped_and_a_plain_name_is_accepted() -> None:
    """Contract section 3: the value is stripped; letters, digits, '.', '_', '/', '-', spaces."""
    settings = make_settings(http_user_agent="  fyp-collector_2/1.0 test  ")

    assert settings.http_user_agent == "fyp-collector_2/1.0 test"


def test_user_agent_of_exactly_one_hundred_characters_is_accepted() -> None:
    """Contract section 3: the pattern allows 1 + 99 characters."""
    value = "c" * 100

    assert make_settings(http_user_agent=value).http_user_agent == value


def test_an_empty_user_agent_variable_counts_as_not_set(monkeypatch: pytest.MonkeyPatch) -> None:
    """Integration note I-6: an EMPTY environment variable gives the default (a Phase 2 rule)."""
    monkeypatch.setenv("HTTP_USER_AGENT", "")

    assert make_settings().http_user_agent == "traffic-collector/0.1"


# ---------------------------------------------------------------------
# T-F-04: IMAGE_DOWNLOAD_HOSTS
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "refused_value",
    [
        "https://pictures.example.org",  # a scheme
        "pictures.example.org:443",  # a port
        "*.example.org",  # a wildcard
        "pictures.example.org/frames",  # a path
        "localhost",  # a name without a dot
        "pictures.example.org,localhost",  # one good host does not excuse a bad one
        "pictures_host.example.org",  # an underscore is not part of a host name
        "-pictures.example.org",  # a label may not start with a hyphen
    ],
)
def test_image_download_hosts_refuses_anything_but_plain_host_names(refused_value: str) -> None:
    """T-F-04 (contract section 3): no scheme, no port, no '*', no name without a dot."""
    with pytest.raises(ValidationError) as caught:
        make_settings(image_download_hosts=refused_value)

    message = str(caught.value)
    assert "IMAGE_DOWNLOAD_HOSTS" in message
    assert (refused_value in message) is False


@pytest.mark.parametrize("empty_value", ["", "   ", ",", " , ,"])
def test_image_download_hosts_refuses_an_empty_list(empty_value: str) -> None:
    """T-F-04 (contract section 3): at least one host after splitting."""
    with pytest.raises(ValidationError) as caught:
        make_settings(image_download_hosts=empty_value)

    assert "IMAGE_DOWNLOAD_HOSTS" in str(caught.value)


def test_two_image_download_hosts_are_accepted_and_the_list_is_lower_cased() -> None:
    """T-F-04 (contract section 3): the list property splits, strips and lower-cases."""
    settings = make_settings(image_download_hosts="Images.Data.Gov.SG, Second-Host.Example.ORG")

    assert settings.image_download_hosts_list == ["images.data.gov.sg", "second-host.example.org"]


def test_image_download_hosts_list_ignores_an_empty_entry() -> None:
    """Contract section 3: a doubled comma does not create an empty host."""
    settings = make_settings(image_download_hosts="images.data.gov.sg,,second.example.org,")

    assert settings.image_download_hosts_list == ["images.data.gov.sg", "second.example.org"]


# ---------------------------------------------------------------------
# T-F-05: NAGER_API_VERSION
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("given", "expected"),
    [(" V4 ", "v4"), ("V3", "v3"), ("Both", "both"), ("v4", "v4")],
)
def test_nager_api_version_is_stripped_and_lower_cased(given: str, expected: str) -> None:
    """T-F-05 (contract section 3): ' V4 ' is accepted as 'v4'."""
    assert make_settings(nager_api_version=given).nager_api_version == expected


@pytest.mark.parametrize("refused_value", ["v5", "v2", "v3,v4", "all"])
def test_nager_api_version_refuses_an_unknown_value(refused_value: str) -> None:
    """T-F-05 (contract section 3): only both, v3 and v4 exist."""
    with pytest.raises(ValidationError) as caught:
        make_settings(nager_api_version=refused_value)

    assert "nager_api_version" in str(caught.value).lower()


def test_nager_api_version_from_the_environment_is_tidied(monkeypatch: pytest.MonkeyPatch) -> None:
    """T-F-05 (contract section 3): the same tidying applies to an environment variable."""
    monkeypatch.setenv("NAGER_API_VERSION", "V4")

    assert make_settings().nager_api_version == "v4"


# ---------------------------------------------------------------------
# T-F-06: bounds
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("field_name", "refused_value"),
    [
        ("image_max_bytes", 1023),
        ("image_max_bytes", 50_000_001),
        ("image_max_pixels", 0),
        ("image_max_pixels", 89_478_486),
        ("backfill_pause_seconds", 1.5),
        ("backfill_pause_seconds", 1.999),
        ("backfill_pause_seconds", 300.5),
        ("health_images_stale_seconds", 0),
        ("health_weather_stale_seconds", 0),
        ("health_holidays_stale_seconds", 0),
        ("health_images_stale_seconds", -1),
    ],
)
def test_a_value_outside_its_bounds_is_refused(field_name: str, refused_value: float) -> None:
    """T-F-06 (contract section 3): the bounds of the number settings."""
    with pytest.raises(ValidationError) as caught:
        make_settings(**{field_name: refused_value})

    assert field_name in str(caught.value)


@pytest.mark.parametrize(
    ("field_name", "accepted_value"),
    [
        ("image_max_bytes", 1024),
        ("image_max_bytes", 50_000_000),
        ("image_max_pixels", 1),
        ("image_max_pixels", 89_478_485),
        ("backfill_pause_seconds", 2.0),
        ("backfill_pause_seconds", 300.0),
        ("health_images_stale_seconds", 1),
        ("health_weather_stale_seconds", 1),
        ("health_holidays_stale_seconds", 1),
    ],
)
def test_a_value_on_its_bound_is_accepted(field_name: str, accepted_value: float) -> None:
    """T-F-06 (contract section 3): 2.0 is accepted where 1.5 is refused, and so on."""
    settings = make_settings(**{field_name: accepted_value})

    assert getattr(settings, field_name) == accepted_value


@pytest.mark.parametrize("refused_value", ["2024-13-01", "01/02/2024", "yesterday"])
def test_backfill_start_date_must_be_an_iso_date(refused_value: str) -> None:
    """Contract section 3: BACKFILL_START_DATE is a valid ISO date."""
    with pytest.raises(ValidationError) as caught:
        make_settings(backfill_start_date=refused_value)

    assert "backfill_start_date" in str(caught.value)


def test_backfill_start_date_accepts_an_iso_text() -> None:
    """Contract section 3: a YYYY-MM-DD text becomes a date."""
    assert make_settings(backfill_start_date="2025-02-28").backfill_start_date == date(2025, 2, 28)


# ---------------------------------------------------------------------
# T-F-07: the key rule is not a settings rule
# ---------------------------------------------------------------------
@pytest.mark.parametrize("empty_key", ["", "   "])
def test_lta_datamall_with_an_empty_key_is_accepted_by_settings(empty_key: str) -> None:
    """T-F-07 (contract SET-4): this combination stops the WORKER, not the settings.

    If Settings refused it, the API, Alembic and the tests would stop too on a
    PC whose .env has this combination.
    """
    settings = make_settings(traffic_image_source="lta_datamall", lta_account_key=empty_key)

    assert settings.traffic_image_source == "lta_datamall"
    assert settings.lta_account_key.get_secret_value().strip() == ""


def test_a_key_is_not_shown_by_repr_of_the_settings() -> None:
    """Hard rule 1 and contract CV-4: a key held by the settings is never printed."""
    fake_key = "test-lta-key-not-real"

    settings = make_settings(lta_account_key=fake_key, data_gov_sg_api_key=fake_key + "-2")

    assert settings.lta_account_key.get_secret_value() == fake_key
    assert (fake_key in repr(settings)) is False
    assert (fake_key in str(settings)) is False
