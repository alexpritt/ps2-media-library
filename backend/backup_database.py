"""Create a verified SQLite snapshot without replacing an existing file."""

import argparse
import sqlite3
from pathlib import Path


def snapshot(source: Path, destination: Path) -> None:
    source = source.resolve(strict=True)
    destination = destination.resolve()
    if source == destination:
        raise ValueError("Source and destination must be different files.")

    with destination.open("xb"):
        pass
    try:
        source_db = sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True)
        try:
            target_db = sqlite3.connect(str(destination))
            try:
                source_db.backup(target_db)
                result = target_db.execute("PRAGMA quick_check").fetchone()
                if result != ("ok",):
                    raise RuntimeError(f"Backup integrity check failed: {result}")
            finally:
                target_db.close()
        finally:
            source_db.close()
    except Exception:
        destination.unlink()
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Existing database or verified backup")
    parser.add_argument("destination", type=Path, help="New snapshot file; must not already exist")
    args = parser.parse_args()
    snapshot(args.source, args.destination)
    print(f"Verified snapshot created at {args.destination}")


if __name__ == "__main__":
    main()
