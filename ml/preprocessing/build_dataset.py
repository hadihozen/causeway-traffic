"""Same as `python -m app.dataset.build`; all logic lives in backend/app."""

if __name__ == "__main__":
    from app.dataset.build import main

    raise SystemExit(main())
