import os
import sqlite3
import subprocess
import sys
import time
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, create_engine

import check_backup
import main
from backup_database import snapshot


@pytest.fixture
def application_backup(tmp_path):
    source = tmp_path / "source.db"
    backup = tmp_path / "backup.db"
    engine = create_engine(f"sqlite:///{source}")
    try:
        with patch.object(main, "engine", engine):
            main.create_db_and_tables()
            main.run_schema_migrations()
            with Session(engine) as session:
                session.add(main.MediaItem(id=17, title="Saved Game", category="Games", genre="Action"))
                session.add(main.SyncedWishlistEntry(
                    kind="music", wishlist_id="saved-album", revision=1,
                    item_json='{"title":"Saved Album"}',
                ))
                session.commit()
        snapshot(source, backup)
    finally:
        engine.dispose()
    return backup


def test_checked_backup_restores_into_an_isolated_application(application_backup, tmp_path):
    original_bytes = application_backup.read_bytes()
    original_stat = application_backup.stat()
    check_backup.check_backup(application_backup, max_age_hours=1)
    assert application_backup.read_bytes() == original_bytes
    assert application_backup.stat().st_mtime_ns == original_stat.st_mtime_ns

    restored = tmp_path / "restored.db"
    snapshot(application_backup, restored)
    engine = create_engine(f"sqlite:///{restored}", connect_args={"check_same_thread": False})
    try:
        with patch.object(main, "engine", engine), patch.object(
            main, "start_pricing_refresh_scheduler"
        ), patch.object(main, "fetch_image_data_uri", return_value=None), TestClient(main.app) as client:
            response = client.get("/api/media/17")
            assert response.status_code == 200
            assert response.json()["title"] == "Saved Game"
            with Session(engine) as session:
                item = session.get(main.SyncedWishlistEntry, ("music", "saved-album"))
                assert item is not None
                assert item.item_json == '{"title":"Saved Album"}'
    finally:
        engine.dispose()


@pytest.mark.parametrize(("offset", "message"), [
    (-7200, "older than"),
    (120, "in the future"),
])
def test_backup_age_is_checked(application_backup, offset, message):
    timestamp = time.time() + offset
    os.utime(application_backup, (timestamp, timestamp))
    with pytest.raises(check_backup.BackupCheckError, match=message):
        check_backup.check_backup(application_backup, max_age_hours=1)


@pytest.mark.parametrize("suffix", ["-wal", "-journal"])
def test_backup_with_sidecar_is_not_treated_as_standalone(application_backup, suffix):
    sidecar = application_backup.with_name(application_backup.name + suffix)
    sidecar.write_bytes(b"")
    with pytest.raises(check_backup.BackupCheckError, match="sidecar"):
        check_backup.check_backup(application_backup, max_age_hours=1)


def test_sidecar_appearing_during_check_fails(application_backup):
    connect = sqlite3.connect
    sidecar = application_backup.with_name(application_backup.name + "-wal")

    def connect_with_late_sidecar(*args, **kwargs):
        connection = connect(*args, **kwargs)

        class Connection:
            def execute(self, *args):
                return connection.execute(*args)

            def close(self):
                connection.close()
                sidecar.write_bytes(b"")

        return Connection()

    with patch.object(check_backup.sqlite3, "connect", side_effect=connect_with_late_sidecar):
        with pytest.raises(check_backup.BackupCheckError, match="sidecar"):
            check_backup.check_backup(application_backup, max_age_hours=1)


def test_missing_corrupt_or_unrelated_database_fails(tmp_path):
    missing = tmp_path / "missing.db"
    with pytest.raises(check_backup.BackupCheckError, match="Could not inspect"):
        check_backup.check_backup(missing, max_age_hours=1)

    corrupt = tmp_path / "corrupt.db"
    corrupt.write_bytes(b"not a database")
    with pytest.raises(check_backup.BackupCheckError, match="Could not inspect"):
        check_backup.check_backup(corrupt, max_age_hours=1)

    unrelated = tmp_path / "unrelated.db"
    with sqlite3.connect(unrelated) as connection:
        connection.execute("CREATE TABLE example (id INTEGER)")
    with pytest.raises(check_backup.BackupCheckError, match="missing required application tables"):
        check_backup.check_backup(unrelated, max_age_hours=1)


def test_backup_check_cli_reports_success_and_failure(application_backup, tmp_path):
    command = [sys.executable, check_backup.__file__, str(application_backup), "--max-age-hours", "1"]
    success = subprocess.run(command, capture_output=True, text=True, timeout=10, check=False)
    assert success.returncode == 0
    assert success.stdout.strip() == "Backup check passed"

    missing = subprocess.run(
        [sys.executable, check_backup.__file__, str(tmp_path / "missing.db"), "--max-age-hours", "1"],
        capture_output=True, text=True, timeout=10, check=False,
    )
    assert missing.returncode == 1
    assert "Backup check failed" in missing.stderr

    for invalid in ("0", "-1", "nan", "inf"):
        result = subprocess.run(command[:-1] + [invalid], capture_output=True, text=True, timeout=10, check=False)
        assert result.returncode == 2
