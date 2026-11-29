"""Same as `python -m app.serving.register`; all logic lives in backend/app."""

if __name__ == "__main__":
    from app.serving.register import main

    raise SystemExit(main())
