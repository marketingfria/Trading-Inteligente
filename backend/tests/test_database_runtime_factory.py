import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.db.runtime import create_database_runtime


def test_create_database_runtime_uses_isolated_sqlite_file(tmp_path):
    database_path = tmp_path / "android-runtime.sqlite3"
    runtime = create_database_runtime(f"sqlite:///{database_path}")

    try:
        assert runtime.backend == "SQLITE_LOCAL"
        with runtime.engine.connect() as connection:
            assert connection.scalar(text("SELECT 1")) == 1

        with runtime.session_factory() as session:
            assert session.execute(text("SELECT 2")).scalar_one() == 2
    finally:
        runtime.dispose()


def test_sqlite_runtime_enforces_foreign_keys_on_every_connection(tmp_path):
    runtime = create_database_runtime(f"sqlite:///{tmp_path / 'foreign-keys.sqlite3'}")

    try:
        with runtime.engine.begin() as connection:
            assert connection.scalar(text("PRAGMA foreign_keys")) == 1
            connection.execute(text("CREATE TABLE runtime_parent (id INTEGER PRIMARY KEY)"))
            connection.execute(text(
                "CREATE TABLE runtime_child (parent_id INTEGER NOT NULL "
                "REFERENCES runtime_parent(id))"
            ))

        with pytest.raises(IntegrityError):
            with runtime.engine.begin() as connection:
                connection.execute(text(
                    "INSERT INTO runtime_child (parent_id) VALUES (999)"
                ))

        runtime.engine.dispose()
        with runtime.engine.connect() as connection:
            assert connection.scalar(text("PRAGMA foreign_keys")) == 1
    finally:
        runtime.dispose()


def test_create_database_runtime_rejects_empty_url():
    with pytest.raises(ValueError, match="URL de base de datos"):
        create_database_runtime("   ")


def test_host_owned_runtimes_isolate_and_persist_sqlite_data(tmp_path):
    create_host_runtime = create_database_runtime

    first_path = tmp_path / "host-first.sqlite3"
    second_path = tmp_path / "host-second.sqlite3"
    first = create_host_runtime(f"sqlite:///{first_path}")
    second = create_host_runtime(f"sqlite:///{second_path}")

    try:
        with first.engine.begin() as connection:
            connection.execute(text("CREATE TABLE runtime_probe (value TEXT NOT NULL)"))
            connection.execute(text("INSERT INTO runtime_probe (value) VALUES ('first-only')"))
        with second.engine.begin() as connection:
            connection.execute(text("CREATE TABLE runtime_probe (value TEXT NOT NULL)"))
            connection.execute(text("INSERT INTO runtime_probe (value) VALUES ('second-only')"))
    finally:
        first.dispose()
        second.dispose()

    reopened_first = create_host_runtime(f"sqlite:///{first_path}")
    reopened_second = create_host_runtime(f"sqlite:///{second_path}")
    try:
        with reopened_first.engine.connect() as connection:
            assert connection.scalar(text("SELECT value FROM runtime_probe")) == "first-only"
        with reopened_second.engine.connect() as connection:
            assert connection.scalar(text("SELECT value FROM runtime_probe")) == "second-only"
    finally:
        reopened_first.dispose()
        reopened_second.dispose()


def test_database_runtime_dispose_is_idempotent_and_engine_can_reconnect(tmp_path):
    database_path = tmp_path / "runtime-lifecycle.sqlite3"
    runtime = create_database_runtime(f"sqlite:///{database_path}")

    with runtime.engine.begin() as connection:
        connection.execute(text("CREATE TABLE lifecycle_probe (value INTEGER NOT NULL)"))
        connection.execute(text("INSERT INTO lifecycle_probe (value) VALUES (7)"))

    runtime.dispose()
    runtime.dispose()

    # SQLAlchemy Engine.dispose() releases pooled connections; the engine
    # remains reusable and reconnects on demand without losing file data.
    with runtime.engine.connect() as connection:
        assert connection.scalar(text("SELECT value FROM lifecycle_probe")) == 7

    runtime.dispose()
