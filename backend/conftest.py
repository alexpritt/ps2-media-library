"""Shared pytest configuration for the backend test suite.

Sets isolated environment variables *before* `main` is imported by any test
module, so the test suite always runs against a throwaway temp SQLite file
instead of the real `backend/media.db`, and never starts the live pricing
auto-refresh background thread.
"""
import os
import tempfile
from pathlib import Path

_TEST_DB_DIR = tempfile.mkdtemp(prefix="ps2ml_test_db_")
os.environ["DATABASE_PATH"] = str(Path(_TEST_DB_DIR) / "test_media.db")
os.environ.setdefault("ADMIN_PASSWORD", "test-admin-password")
os.environ.setdefault("ENABLE_PRICE_AUTO_REFRESH", "false")
