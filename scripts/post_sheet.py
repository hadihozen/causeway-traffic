"""Same as `python -m app.sheets.post_sheet`; all logic lives in backend/app."""

if __name__ == "__main__":
    from app.sheets.post_sheet import main

    raise SystemExit(main())
