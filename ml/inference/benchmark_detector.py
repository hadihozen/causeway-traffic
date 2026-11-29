"""Same as `python -m app.cvtools.benchmark`; all logic lives in backend/app."""

if __name__ == "__main__":
    from app.cvtools.benchmark import main

    raise SystemExit(main())
