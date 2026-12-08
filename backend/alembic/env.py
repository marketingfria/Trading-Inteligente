from logging.config import fileConfig
import os

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.db.base import Base
from app.db import models  # noqa: F401
from app.db.runtime import _normalize_database_url

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Alembic must not import app.db.session: that module intentionally creates
# the server's process-wide engine. Resolve the CLI URL directly instead, or
# use the connection explicitly supplied by an embedded/test host.
DATABASE_URL = _normalize_database_url(
    os.getenv("DATABASE_URL", config.get_main_option("sqlalchemy.url"))
)
config.set_main_option("sqlalchemy.url", DATABASE_URL.replace("%", "%%"))
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=DATABASE_URL,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def _run_migrations_on_connection(connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        version_table_schema=config.attributes.get("version_table_schema"),
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    # Test and embedded hosts may supply an already-isolated connection. This
    # keeps Alembic on that connection instead of opening DATABASE_URL and
    # accidentally applying migrations to the application's default schema.
    supplied_connection = config.attributes.get("connection")
    if supplied_connection is not None:
        _run_migrations_on_connection(supplied_connection)
        return

    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        _run_migrations_on_connection(connection)


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
