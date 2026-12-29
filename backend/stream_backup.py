"""Write a verified SQLite snapshot to stdout for an off-site backup."""

import argparse
import shutil
import sys
import tempfile
from pathlib import Path

from backup_database import snapshot


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="collection-backup-") as directory:
        backup = Path(directory) / "snapshot.db"
        snapshot(args.source, backup)
        with backup.open("rb") as source:
            shutil.copyfileobj(source, sys.stdout.buffer)
        sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
