import sqlite3

import pytest

from backup_database import snapshot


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
