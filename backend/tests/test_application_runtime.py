import pytest

from app.db.base import Base
from app.db.runtime import create_database_runtime
from app.services.application_runtime import create_application_runtime
from app.services.paper_position_service import PaperPositionService


def test_application_runtime_uses_one_factory_for_all_service_groups(tmp_path):
    database_path = tmp_path / "application-runtime.sqlite3"
    database = create_database_runtime(f"sqlite:///{database_path}")
    Base.metadata.create_all(bind=database.engine)

    try:
        runtime = create_application_runtime(database.session_factory)

        assert runtime.session_factory is database.session_factory
        assert runtime.paper.session_factory is database.session_factory
        assert runtime.paper.market_data is runtime.market_data
        assert runtime.portfolio._session_factory is database.session_factory
        assert runtime.risk._session_factory is database.session_factory
        assert runtime.paper.orders._session_factory is database.session_factory
        assert runtime.paper.positions._session_factory is database.session_factory
    finally:
        database.dispose()


def test_application_runtimes_keep_separate_sqlite_databases(tmp_path):
    first_db = create_database_runtime(f"sqlite:///{tmp_path / 'first.sqlite3'}")
    second_db = create_database_runtime(f"sqlite:///{tmp_path / 'second.sqlite3'}")
    Base.metadata.create_all(bind=first_db.engine)
    Base.metadata.create_all(bind=second_db.engine)

    try:
        first = create_application_runtime(first_db.session_factory)
        second = create_application_runtime(second_db.session_factory)

        assert first.session_factory is not second.session_factory
        assert first.paper.session_factory is not second.paper.session_factory
        assert first.portfolio._session_factory is not second.portfolio._session_factory
        assert first.risk._session_factory is not second.risk._session_factory
    finally:
        first_db.dispose()
        second_db.dispose()


def test_paper_position_service_requires_explicit_session_factory():
    with pytest.raises(TypeError):
        PaperPositionService()

    with pytest.raises(ValueError, match="fábrica de sesiones"):
        PaperPositionService(None)

def test_importing_application_runtime_does_not_load_server_or_global_database(tmp_path):
    import os
    import subprocess
    import sys
    from pathlib import Path

    backend_dir = Path(__file__).resolve().parents[1]
    script = """
import sys
import app.services.application_runtime
assert "fastapi" not in sys.modules
assert "app.db.session" not in sys.modules
"""
    environment = os.environ.copy()
    # An invalid URL must not be parsed merely by importing the domain runtime.
    environment["DATABASE_URL"] = "this-is-not-a-database-url"

    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=backend_dir,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr


def test_importing_database_runtime_factory_does_not_create_server_database(tmp_path):
    import os
    import subprocess
    import sys
    from pathlib import Path

    backend_dir = Path(__file__).resolve().parents[1]
    script = """
import sys
from app.db.runtime import create_database_runtime
assert "app.db.session" not in sys.modules
runtime = create_database_runtime("sqlite://")
assert "app.db.session" not in sys.modules
runtime.dispose()
"""
    environment = os.environ.copy()
    environment["DATABASE_URL"] = "this-is-not-a-database-url"

    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=backend_dir,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr


def test_alembic_uses_host_connection_without_loading_server_database(tmp_path):
    import os
    import subprocess
    import sys
    from pathlib import Path

    backend_dir = Path(__file__).resolve().parents[1]
    script = """
import sys
from pathlib import Path
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine

backend_dir = Path.cwd()
config = Config(str(backend_dir / "alembic.ini"))
config.set_main_option("script_location", str(backend_dir / "alembic"))
engine = create_engine("sqlite://")
try:
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    assert "app.db.session" not in sys.modules
finally:
    engine.dispose()
"""
    environment = os.environ.copy()
    # A host-provided connection must be sufficient; this invalid URL must
    # never trigger creation of the server's default database runtime.
    environment["DATABASE_URL"] = "this-is-not-a-database-url"

    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=backend_dir,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
