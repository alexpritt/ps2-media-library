"""Check a completed, standalone application backup for freshness and integrity."""

import argparse
import math
import sqlite3
import sys
import time
from pathlib import Path


REQUIRED_TABLES = frozenset({
    "mediaitem",
    "gamesystem",
    "removeddefaultsystem",
    "wishlistgame",
    "syncedwishlistentry",
    "wishlisttransferrecord",
    "mediasharelink",
    "pricejob",
    "schema_migration",
})


class BackupCheckError(Exception):
    pass


def require_standalone(path: Path) -> None:
    for suffix in ("-wal", "-journal"):
        if Path(str(path) + suffix).exists():
            raise BackupCheckError("Backup has a SQLite sidecar; check a completed standalone snapshot.")


def check_backup(path: Path, max_age_hours: float) -> None:
    if not math.isfinite(max_age_hours) or max_age_hours <= 0:
        raise ValueError("Maximum age must be a positive finite number of hours.")
    try:
        path = path.resolve(strict=True)
        if not path.is_file():
            raise BackupCheckError("Backup is not a regular file.")
        initial = path.stat()
        age_seconds = time.time() - initial.st_mtime
        if age_seconds < -60:
            raise BackupCheckError("Backup modification time is in the future.")
        if age_seconds / 3600 > max_age_hours:
            raise BackupCheckError("Backup is older than the allowed maximum age.")
        require_standalone(path)

        connection = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
        try:
            if connection.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise BackupCheckError("Backup failed the SQLite integrity check.")
            tables = {
                row[0] for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            missing = REQUIRED_TABLES - tables
            if missing:
                raise BackupCheckError("Backup is missing required application tables: " + ", ".join(sorted(missing)))
        finally:
            connection.close()

        require_standalone(path)
        final = path.stat()
        if (initial.st_size, initial.st_mtime_ns, initial.st_ino) != (
            final.st_size, final.st_mtime_ns, final.st_ino
        ):
            raise BackupCheckError("Backup changed during the check.")
    except (OSError, sqlite3.Error) as exc:
        raise BackupCheckError(f"Could not inspect backup ({type(exc).__name__}).") from exc


def positive_hours(value: str) -> float:
    try:
        hours = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a positive finite number") from exc
    if not math.isfinite(hours) or hours <= 0:
        raise argparse.ArgumentTypeError("must be a positive finite number")
    return hours


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path, help="Completed standalone SQLite snapshot")
    parser.add_argument("--max-age-hours", type=positive_hours, required=True)
    args = parser.parse_args(argv)
    try:
        check_backup(args.backup, args.max_age_hours)
    except BackupCheckError as exc:
        print(f"Backup check failed: {exc}", file=sys.stderr)
        return 1
    print("Backup check passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
