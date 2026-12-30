from unittest.mock import patch

import pytest
from sqlalchemy import event, text
from sqlmodel import create_engine

import main


def test_migrations_resume_after_failure_and_do_not_repeat(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'migration.db'}")
    try:
        with patch.object(main, "engine", engine):
            main.create_db_and_tables()
            with patch.object(main, "ensure_rating_column", side_effect=RuntimeError("interrupted")):
                with pytest.raises(RuntimeError, match="interrupted"):
                    main.run_schema_migrations()
            with engine.connect() as connection:
                assert connection.execute(text("SELECT version FROM schema_migration")).fetchall() == [(1,)]
            with patch.object(main, "ensure_release_date_column", side_effect=AssertionError("repeated")):
                main.run_schema_migrations()
                main.run_schema_migrations()
            with engine.begin() as connection:
                assert len(connection.execute(text("SELECT version FROM schema_migration")).fetchall()) == 18
                connection.execute(text("INSERT INTO schema_migration (version) VALUES (999)"))
            with pytest.raises(RuntimeError, match="newer application"):
                main.run_schema_migrations()
            with pytest.raises(RuntimeError, match="newer application"):
                main.on_startup()
    finally:
        engine.dispose()


def test_column_and_backfill_roll_back_together_on_failure(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    try:
        with engine.begin() as connection:
            connection.execute(text("CREATE TABLE mediaitem (id INTEGER PRIMARY KEY, category VARCHAR)"))
            connection.execute(text("INSERT INTO mediaitem (category) VALUES ('Games')"))

        def fail_backfill(connection, cursor, statement, parameters, context, executemany):
            if statement.startswith("UPDATE mediaitem SET rating"):
                raise RuntimeError("interrupted backfill")

        event.listen(engine, "before_cursor_execute", fail_backfill)
        with patch.object(main, "engine", engine):
            with pytest.raises(RuntimeError, match="interrupted backfill"):
                main.ensure_rating_column()
            event.remove(engine, "before_cursor_execute", fail_backfill)
            with engine.connect() as connection:
                assert "rating" not in {row[1] for row in connection.execute(text("PRAGMA table_info(mediaitem)"))}
            main.ensure_rating_column()
            with engine.connect() as connection:
                assert connection.execute(text("SELECT rating FROM mediaitem")).scalar() == "RP"
    finally:
        engine.dispose()


def test_previous_schema_version_refuses_share_link_database(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'share-migration.db'}")
    try:
        with patch.object(main, "engine", engine):
            main.create_db_and_tables()
            main.run_schema_migrations()
            previous_migrations = main.schema_migrations()[:-1]
            with patch.object(main, "schema_migrations", return_value=previous_migrations):
                with pytest.raises(RuntimeError, match="newer application"):
                    main.check_schema_compatibility()
    finally:
        engine.dispose()
