import pytest

from app.db.base import Base
from app.db.session import create_database_runtime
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
