"""Same as `python -m app.serving.activate`; all logic lives in backend/app."""

if __name__ == "__main__":
    from app.serving.activate import main

    raise SystemExit(main())
