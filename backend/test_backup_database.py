import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from backup_database import snapshot
from check_backup_lifecycle import validate_lifecycle


def test_snapshot_includes_wal_data_and_does_not_replace_existing_files(tmp_path):
    source = tmp_path / "source.db"
    backup = tmp_path / "backup.db"
    with sqlite3.connect(source) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("CREATE TABLE items (title TEXT)")
        connection.execute("INSERT INTO items VALUES ('kept')")
        connection.commit()
        snapshot(source, backup)
    with sqlite3.connect(backup) as connection:
        assert connection.execute("SELECT title FROM items").fetchall() == [("kept",)]
    with pytest.raises(FileExistsError):
        snapshot(source, backup)
    with sqlite3.connect(backup) as connection:
        assert connection.execute("SELECT title FROM items").fetchall() == [("kept",)]


def test_invalid_source_leaves_no_snapshot(tmp_path):
    source = tmp_path / "invalid.db"
    source.write_text("not a database")
    backup = tmp_path / "backup.db"
    with pytest.raises(sqlite3.DatabaseError):
        snapshot(source, backup)
    assert not backup.exists()


def test_streamed_backup_includes_wal_data(tmp_path):
    source = tmp_path / "source.db"
    with sqlite3.connect(source) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("CREATE TABLE items (title TEXT)")
        connection.execute("INSERT INTO items VALUES ('kept')")
        connection.commit()
        result = subprocess.run(
            [sys.executable, str(Path(__file__).with_name("stream_backup.py")), str(source)],
            capture_output=True, check=True,
        )
    restored = tmp_path / "restored.db"
    restored.write_bytes(result.stdout)
    with sqlite3.connect(restored) as connection:
        assert connection.execute("SELECT title FROM items").fetchall() == [("kept",)]


def test_streamed_backup_failure_does_not_emit_database_bytes(tmp_path):
    source = tmp_path / "invalid.db"
    source.write_text("not a database")
    result = subprocess.run(
        [sys.executable, str(Path(__file__).with_name("stream_backup.py")), str(source)],
        capture_output=True,
    )
    assert result.returncode != 0
    assert result.stdout == b""


def test_backup_lifecycle_requires_dedicated_30_day_rule():
    rule = {"Status": "Enabled", "Filter": {"Prefix": "collection/"}, "Expiration": {"Days": 30}}
    validate_lifecycle({"Rules": [rule]})
    validate_lifecycle({"Rules": [rule, {
        "Status": "Enabled", "Filter": {"Prefix": ""},
        "AbortIncompleteMultipartUpload": {"DaysAfterInitiation": 7},
    }]})
    for configuration in (
        {"Rules": []},
        {"Rules": [{**rule, "Expiration": {"Days": 7}}]},
        {"Rules": [{**rule, "Filter": {"Prefix": ""}}]},
        {"Rules": [rule, {**rule}]},
        {"Rules": [rule, {"Status": "Enabled", "Transitions": [{"Days": 1}]}]},
    ):
        with pytest.raises(ValueError):
            validate_lifecycle(configuration)
