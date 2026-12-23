"""Alembic environment. Reuses the app's engine, so DATABASE_URL (and its SQLite
dev default) is resolved in exactly one place: db.py."""

from logging.config import fileConfig

from alembic import context

import models  # noqa: F401  (registers every table on Base.metadata)
from db import DATABASE_URL, Base, engine

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

# Created by embeddings.ensure_schema(), possibly in a separate vector database.
UNMANAGED_TABLES = {"product_embeddings", "product_v2_embeddings"}


def include_name(name, type_, parent_names):
    return not (type_ == "table" and name in UNMANAGED_TABLES)


def run_migrations_offline() -> None:
    """Emit SQL instead of running it. 0001 inspects the live database, so start
    from a later revision: `alembic upgrade 0001:head --sql`."""
    context.configure(
        url=DATABASE_URL,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_name=include_name,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
