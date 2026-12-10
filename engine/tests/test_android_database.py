import sqlite3

import pytest

from trading_engine.android_database import (
    LocalDatabaseError,
    SQLiteMigration,
    connect_local_database,
    migrate_database,
)


def test_connect_creates_versioned_private_store_and_enables_safe_pragmas(tmp_path):
    path = tmp_path / "private" / "trading.sqlite3"

    connection = connect_local_database(path)
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 1
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert str(connection.execute("PRAGMA journal_mode").fetchone()[0]).lower() == "wal"
        assert connection.execute(
            "SELECT COUNT(*) FROM paper_schema_migrations"
        ).fetchone()[0] == 1
        assert connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='paper_store_metadata'"
        ).fetchone() is not None
    finally:
        connection.close()


def test_reopening_database_does_not_repeat_migrations(tmp_path):
    path = tmp_path / "trading.sqlite3"
    first = connect_local_database(path)
    first.close()

    second = connect_local_database(path)
    try:
        assert second.execute("PRAGMA user_version").fetchone()[0] == 1
        assert second.execute(
            "SELECT COUNT(*) FROM paper_schema_migrations"
        ).fetchone()[0] == 1
    finally:
        second.close()


def test_migration_history_cannot_be_updated_or_deleted(tmp_path):
    connection = connect_local_database(tmp_path / "trading.sqlite3")
    try:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "UPDATE paper_schema_migrations SET name='changed' WHERE version=1"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("DELETE FROM paper_schema_migrations WHERE version=1")
    finally:
        connection.close()


def test_database_rejects_a_schema_version_newer_than_the_app(tmp_path):
    connection = sqlite3.connect(tmp_path / "future.sqlite3", isolation_level=None)
    try:
        connection.execute("PRAGMA user_version = 99")
        with pytest.raises(LocalDatabaseError, match="más reciente"):
            migrate_database(connection)
    finally:
        connection.close()


def test_database_rejects_migration_checksum_drift(tmp_path):
    connection = connect_local_database(tmp_path / "drift.sqlite3")
    try:
        connection.execute("DROP TRIGGER paper_schema_migrations_no_update")
        connection.execute(
            "UPDATE paper_schema_migrations SET checksum='invalid' WHERE version=1"
        )
        with pytest.raises(LocalDatabaseError, match="checksum"):
            migrate_database(connection)
    finally:
        connection.close()


def test_failed_migration_rolls_back_ddl_history_and_user_version(tmp_path):
    connection = connect_local_database(tmp_path / "rollback.sqlite3")
    migration_set = (
        SQLiteMigration(
            version=1,
            name="create_local_store_metadata",
            statements=(
                """
                CREATE TABLE paper_store_metadata (
                    key TEXT PRIMARY KEY NOT NULL,
                    value TEXT NOT NULL
                )
                """,
                """
                CREATE TRIGGER paper_store_metadata_no_delete
                BEFORE DELETE ON paper_store_metadata
                BEGIN
                    SELECT RAISE(ABORT, 'paper store metadata cannot be deleted');
                END
                """,
            ),
        ),
        SQLiteMigration(
            version=2,
            name="failing_test_migration",
            statements=(
                "CREATE TABLE should_rollback (id INTEGER PRIMARY KEY)",
                "THIS IS NOT VALID SQL",
            ),
        ),
    )
    try:
        with pytest.raises(LocalDatabaseError, match="No se pudo migrar"):
            migrate_database(connection, migrations=migration_set)
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 1
        assert connection.execute(
            "SELECT COUNT(*) FROM paper_schema_migrations"
        ).fetchone()[0] == 1
        assert connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='should_rollback'"
        ).fetchone() is None
    finally:
        connection.close()


def test_migration_set_must_be_contiguous(tmp_path):
    connection = sqlite3.connect(":memory:", isolation_level=None)
    try:
        invalid = (
            SQLiteMigration(1, "one", ("CREATE TABLE one_table (id INTEGER)",)),
            SQLiteMigration(3, "three", ("CREATE TABLE three_table (id INTEGER)",)),
        )
        with pytest.raises(LocalDatabaseError, match="consecutivas"):
            migrate_database(connection, migrations=invalid)
    finally:
        connection.close()


def test_memory_database_is_supported_for_unit_tests():
    connection = connect_local_database(":memory:")
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 1
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    finally:
        connection.close()
