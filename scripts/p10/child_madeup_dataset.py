"""TEST MODE ONLY: write the MADE-UP dataset of a Phase 10 pipeline run (PR10-2).

Run BY PATH as a child process of the helper, in the test environment:

    python scripts/p10/child_madeup_dataset.py <datasets folder> <name> <project root>

It calls the test helper tests.forecast_fixtures.write_madeup_dataset: made-up
bucket rows with a daily wave for the four camera pairs, 20 days, and NO
waiting-time label (labels_per_block=0, decision D10-4). A forecaster trained
on it therefore gives no waiting time, so a made-up waiting time can never
reach the API or a phone screen in a test run.

Nothing in the dataset is a measurement. The datasets folder must lie outside
the project. The program opens no database connection; it refuses (exit code
2) unless the settings say database_mode "test".
"""

import sys
from pathlib import Path

# Run by path: replace this file's folder on the import path by "scripts".
sys.path[0] = str(Path(__file__).resolve().parents[1])

from p10 import guard  # noqa: E402

PAIRS = (
    ("WOODLANDS", "SG_TO_MY"),
    ("WOODLANDS", "MY_TO_SG"),
    ("TUAS", "SG_TO_MY"),
    ("TUAS", "MY_TO_SG"),
)
DAYS = 20
LABELS_PER_BLOCK = 0  # decision D10-4: never a made-up waiting-time label


def main(argv: list[str]) -> int:
    """0 written, 2 refused or a wrong call."""
    if len(argv) != 3:
        print("usage: child_madeup_dataset.py <datasets folder> <name> <project root>")
        return 2
    folder, name, root = Path(argv[0]).resolve(), argv[1], Path(argv[2]).resolve()
    if not name.startswith("madeup_"):
        print("refused: the dataset name must begin with madeup_")
        return 2
    if guard.is_inside(folder, root):
        print("refused: the datasets folder lies inside the project")
        return 2

    # The test helper lives in backend/tests (package "tests").
    sys.path.insert(1, str(root / "backend"))
    from app.core.config import get_settings

    settings = get_settings()
    # The settings check comes BEFORE the folder is made or anything is written.
    reason = guard.require_test_database(settings)
    if reason is not None:
        print(f"refused: {reason}")
        return 2

    from tests.forecast_fixtures import write_madeup_dataset

    folder.mkdir(parents=True, exist_ok=True)
    written = write_madeup_dataset(
        folder, name=name, pairs=PAIRS, days=DAYS, labels_per_block=LABELS_PER_BLOCK
    )
    print(
        f"P10-DATASET MADE-UP dataset written: name={written.name} days={DAYS} "
        f"pairs={len(PAIRS)} labels_per_block={LABELS_PER_BLOCK}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
