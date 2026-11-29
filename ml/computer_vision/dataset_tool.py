"""Same as `python -m app.cvtools.dataset`; all logic lives in backend/app."""

if __name__ == "__main__":
    from app.cvtools.dataset import main

    raise SystemExit(main())
