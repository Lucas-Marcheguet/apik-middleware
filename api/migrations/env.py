import asyncio
import importlib
import pkgutil
import re
from logging.config import fileConfig

from sqlalchemy.engine import Connection

from alembic import context

from adapters.sqlalchemy import models
from config.settings import Settings
from adapters.sqlalchemy.database import make_engine

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
# This line sets up loggers basically.
if config.config_file_name is not None:
    # Keep loggers already created by the app (migrations also run from src/cli.py).
    fileConfig(config.config_file_name, disable_existing_loggers=False)

# Import every module of the `models` package so that all tables are
# registered on BaseModel.metadata: new models are picked up by
# autogenerate without having to import them here by hand.
for _module in pkgutil.iter_modules(models.__path__):
    importlib.import_module(f"{models.__name__}.{_module.name}")

target_metadata = models.BaseModel.metadata

_CALL_LOGS_OBJECT = re.compile(r"^(call_logs(_\d{4}_\d{2}.*)?|ix_call_logs_.*)$")


def include_object(obj, name, type_, reflected, compare_to) -> bool:
    """Keep autogenerate away from the hand-managed call_logs objects.

    `call_logs` is partitioned by month (partitions are created and dropped at
    runtime by the log maintenance job) and its indexes are written by hand in
    its migration. Reflected, they are absent from the models, so autogenerate
    would emit drop_table/drop_index for them, and the ORM mapping is not the
    DDL source of truth (column types differ).
    """
    if name is not None and type_ in ("table", "index") and _CALL_LOGS_OBJECT.match(name):
        return False
    return True


# Same engine factory (credentials, SSL options) as the API.
settings = Settings()


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode (emit SQL to stdout, no DB connection)."""
    url = make_engine(settings).url.render_as_string(hide_password=False)
    context.configure(
        url=url,
        target_metadata=target_metadata,
        include_object=include_object,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        include_object=include_object,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Create an async engine and run the migrations on one of its connections."""
    connectable = make_engine(settings)

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
