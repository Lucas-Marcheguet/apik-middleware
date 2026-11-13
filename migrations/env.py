import asyncio
import importlib
import pkgutil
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

# Same engine factory (credentials, SSL options) as the API.
settings = Settings()


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode (emit SQL to stdout, no DB connection)."""
    url = make_engine(settings).url.render_as_string(hide_password=False)
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)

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
