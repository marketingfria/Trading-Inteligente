from sqlalchemy import text

from app.db.session import create_database_runtime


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


def test_create_database_runtime_rejects_empty_url():
    import pytest

    with pytest.raises(ValueError, match="URL de base de datos"):
        create_database_runtime("   ")
