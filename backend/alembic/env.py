import sys
from logging.config import fileConfig
from pathlib import Path

from alembic import context

# Ensure backend root directory is in sys.path for importing app modules
backend_dir = Path(__file__).resolve().parent.parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from app.database import Base, create_db_engine, get_database_url
import app.models  # noqa: F401 — must import so all models register with Base.metadata

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config


def get_migration_database_url():
    """Prefer an explicit Alembic URL over the application's default URL."""
    url = config.get_main_option("sqlalchemy.url")
    if url and url.strip():
        return url
    return get_database_url()

# Interpret the config file for Python logging.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Model metadata for 'autogenerate' support
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    Configures the context with the URL constructed dynamically from
    app.database without requiring credentials in alembic.ini.
    """
    url = get_migration_database_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode.

    Creates an Engine using app.database.create_db_engine() which safely
    loads credentials from environment variables.
    """
    connectable = create_db_engine(get_migration_database_url())

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
