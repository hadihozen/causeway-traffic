"""Same as `python -m app.forecasting.benchmark`; all logic lives in backend/app."""

if __name__ == "__main__":
    from app.forecasting.benchmark import main

    raise SystemExit(main())
