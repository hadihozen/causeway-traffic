"""Tests of the forecast step of the demonstration worker: app/workers/demo_worker.py
(Phase 7 contract, section 12.8; test case P7S-62 of section 15.5).

What is checked here (no database; fakes only):

- _run_logged() with a forecast runtime runs the feed first, then forecast_job()
  with anchor = bucket_start(now) - 5 min of the feed's own now (only the anchor
  is asserted: forecast_job reads its own clock, DEMO7-1);
- without a runtime only the feed runs; a failed feed skips the forecast;
- main() prepares the forecast with force=True, the demonstration model folder,
  FORECAST_THREADS and the database name returned by the guard (DEMO7-1), and
  hands the runtime to every feed run.

The feed and forecast_job are replaced ON app.workers.demo_worker (it calls
run_feed_once from its own module and imports forecast_job by name). Every value
is MADE-UP; nothing here is a project result. The existing test_demo_worker.py
is not changed (DEMO7-3).
"""

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from app.core.config import Settings
from app.ml import dataset_rules
from app.workers import demo_worker

# Typed from the contract (section 15.2), not imported.
P7_ENV_NAMES: tuple[str, ...] = (
    "FORECAST_ENABLED",
    "FORECAST_INTERVAL_SECONDS",
    "FORECAST_SETTLE_SECONDS",
    "FORECAST_THREADS",
    "TRAINING_THREADS",
    "PREDICTIONS_MAX_AGE_SECONDS",
)
FIVE_MINUTES: timedelta = timedelta(minutes=5)
MADEUP_REGIONS: Mapping[str, int] = {"demo_woodlands_sg_to_my": 11}


class Recorder:
    """Writes down the feed and forecast calls in order (made-up stand-ins)."""

    def __init__(self, *, feed_error: BaseException | None = None) -> None:
        self.events: list[str] = []
        self.feed_now: list[datetime] = []
        self.feed_kwargs: list[dict[str, Any]] = []
        self.forecast_calls: list[tuple[Any, datetime | None]] = []
        self.feed_error = feed_error

    def feed(self, session_factory: Any, **kwargs: Any) -> int:
        self.events.append("feed")
        self.feed_now.append(kwargs["now"])
        self.feed_kwargs.append(kwargs)
        if self.feed_error is not None:
            raise self.feed_error
        return 4

    def forecast(self, runtime: Any, *, anchor: datetime | None = None) -> None:
        self.events.append("forecast")
        self.forecast_calls.append((runtime, anchor))
        return None


@pytest.fixture
def recorder(monkeypatch: pytest.MonkeyPatch) -> Recorder:
    """Replace the feed and forecast_job ON the demo worker module with a recorder."""
    stand_in = Recorder()
    monkeypatch.setattr(demo_worker, "run_feed_once", stand_in.feed)
    monkeypatch.setattr(demo_worker, "forecast_job", stand_in.forecast)
    return stand_in


def never_called(name: str) -> Any:
    """A stand-in that fails the test when it is called."""

    def call(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError(f"{name} must not be called")

    return call


# ---------------------------------------------------------------------
# P7S-62: _run_logged
# ---------------------------------------------------------------------
def test_the_feed_runs_first_then_the_forecast_for_the_bucket_it_has_just_written(
    recorder: Recorder,
) -> None:
    """P7S-62 (DEMO7-1): feed, then forecast_job(runtime, anchor=bucket_start(now) - 5 min)
    with the now the FEED got; True because the feed worked."""
    runtime = object()

    # Rule (contract DEMO7-1): after a successful feed run, the forecast of its bucket.
    worked = demo_worker._run_logged(
        lambda: None,  # type: ignore[arg-type,return-value]
        seed=7,
        regions=MADEUP_REGIONS,
        forecast=runtime,  # type: ignore[arg-type]
    )

    assert worked is True
    assert recorder.events == ["feed", "forecast"]
    feed_now = recorder.feed_now[0]
    assert feed_now.utcoffset() == timedelta(0)
    assert recorder.forecast_calls == [
        (runtime, dataset_rules.bucket_start(feed_now) - FIVE_MINUTES)
    ]
    assert recorder.feed_kwargs[0]["seed"] == 7
    assert recorder.feed_kwargs[0]["regions"] == MADEUP_REGIONS


def test_without_a_runtime_only_the_feed_runs(recorder: Recorder) -> None:
    """P7S-62 (DEMO7-1): forecast None -> only the feed; still True."""
    worked = demo_worker._run_logged(
        lambda: None,  # type: ignore[arg-type,return-value]
        seed=7,
        regions=MADEUP_REGIONS,
    )

    assert worked is True
    assert recorder.events == ["feed"]
    assert recorder.forecast_calls == []


def test_a_failed_feed_skips_the_forecast_and_returns_false(recorder: Recorder) -> None:
    """P7S-62 (DEMO7-1): only "after a successful feed run": an exception of the feed -> no
    forecast, False, nothing raised."""
    recorder.feed_error = RuntimeError("made-up feed failure")

    worked = demo_worker._run_logged(
        lambda: None,  # type: ignore[arg-type,return-value]
        seed=7,
        regions=MADEUP_REGIONS,
        forecast=object(),  # type: ignore[arg-type]
    )

    assert worked is False
    assert recorder.events == ["feed"]
    assert recorder.forecast_calls == []


def test_the_anchor_is_the_bucket_before_the_one_the_clock_is_in(
    recorder: Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DEMO7-1: with the clock read once at 04:07:30 (made-up) the anchor is 04:00, the
    bucket the feed has just finished."""
    fixed = datetime(2026, 11, 20, 4, 7, 30, tzinfo=UTC)

    class FixedClock(datetime):
        """datetime with a made-up now() (the module reads datetime.now(UTC) once)."""

        @classmethod
        def now(cls, tz: Any = None) -> datetime:  # type: ignore[override]
            return fixed if tz is not None else fixed.replace(tzinfo=None)

    monkeypatch.setattr(demo_worker, "datetime", FixedClock)

    demo_worker._run_logged(
        lambda: None,  # type: ignore[arg-type,return-value]
        seed=7,
        regions=MADEUP_REGIONS,
        forecast=object(),  # type: ignore[arg-type]
    )

    assert recorder.feed_now == [fixed]
    assert recorder.forecast_calls[0][1] == datetime(2026, 11, 20, 4, 0, tzinfo=UTC)


# ---------------------------------------------------------------------
# DEMO7-1: the wiring in main()
# ---------------------------------------------------------------------
def demo_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, **overrides: Any) -> Settings:
    """Demonstration-mode settings without .env (database_mode "demo"); tmp folders."""
    for name in P7_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)
    values: dict[str, Any] = {
        "app_env": "development",
        "demo_mode": True,
        "model_dir": str(tmp_path / "models"),
        "demo_model_dir": str(tmp_path / "demo_models"),
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


class MainStandIns:
    """Replaces every start-up helper of demo_worker.main and writes the calls down."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
        self.settings = settings
        self.session_factory = object()
        self.runtime = object()
        self.prepare_calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
        self.run_calls: list[dict[str, Any]] = []
        monkeypatch.setattr(demo_worker, "_load_settings", lambda: settings)
        monkeypatch.setattr(demo_worker, "configure_logging", lambda settings: None)
        monkeypatch.setattr(demo_worker, "get_engine", lambda: object())
        monkeypatch.setattr(
            demo_worker, "run_database_guard", lambda engine, settings: "causeway_traffic_demo"
        )
        monkeypatch.setattr(demo_worker, "acquire_demo_lock", lambda engine: object())
        monkeypatch.setattr(demo_worker, "_close_quietly", lambda connection: None)
        monkeypatch.setattr(
            demo_worker, "build_session_factory", lambda engine: self.session_factory
        )
        monkeypatch.setattr(demo_worker, "find_demo_regions", lambda factory: MADEUP_REGIONS)
        monkeypatch.setattr(demo_worker, "read_seed", lambda folder: 7)
        monkeypatch.setattr(demo_worker, "prepare_forecast", self._prepare_forecast)
        monkeypatch.setattr(demo_worker, "_run_logged", self._run_logged)

    def _prepare_forecast(self, *args: Any, **kwargs: Any) -> object:
        self.prepare_calls.append((args, kwargs))
        return self.runtime

    def _run_logged(self, session_factory: Any, **kwargs: Any) -> bool:
        self.run_calls.append({"session_factory": session_factory, **kwargs})
        return True


def test_main_prepares_a_forced_forecast_with_the_demo_folder_and_hands_it_on(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """DEMO7-1: main(["--once"]) -> prepare_forecast(settings, session_factory,
    database_name=<the guard's answer>, model_root=settings.demo_model_path, force=True,
    torch_threads=settings.forecast_threads), not gated by FORECAST_ENABLED; the feed run
    gets forecast=<that runtime>; exit 0."""
    settings = demo_settings(monkeypatch, tmp_path, forecast_threads=3)
    assert settings.database_mode == "demo"
    assert settings.forecast_enabled is False
    stand_ins = MainStandIns(monkeypatch, settings)

    exit_code = demo_worker.main(["--once"])

    assert exit_code == 0
    assert len(stand_ins.prepare_calls) == 1
    args, kwargs = stand_ins.prepare_calls[0]
    assert args == (settings, stand_ins.session_factory)
    assert kwargs == {
        "database_name": "causeway_traffic_demo",
        "model_root": settings.demo_model_path,
        "force": True,
        "torch_threads": 3,
    }
    assert len(stand_ins.run_calls) == 1
    assert stand_ins.run_calls[0]["forecast"] is stand_ins.runtime
    assert stand_ins.run_calls[0]["session_factory"] is stand_ins.session_factory


def test_main_outside_demonstration_mode_prepares_no_forecast(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """DEMO7-1 with DEMO7-3: the refusal outside demo mode comes before any forecast step."""
    settings = demo_settings(monkeypatch, tmp_path, app_env="test", demo_mode=False)
    MainStandIns(monkeypatch, settings)
    monkeypatch.setattr(demo_worker, "prepare_forecast", never_called("prepare_forecast"))
    monkeypatch.setattr(demo_worker, "get_engine", never_called("get_engine"))

    exit_code = demo_worker.main(["--once"])

    assert exit_code == 2
