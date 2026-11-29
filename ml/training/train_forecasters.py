"""Same as `python -m app.forecasting.train`; all logic lives in backend/app."""

if __name__ == "__main__":
    from app.forecasting.train import main

    raise SystemExit(main())
