from configparser import ConfigParser
from logging.config import fileConfig
import os

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.db.models import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)


def _ini_sqlalchemy_url() -> str | None:
    path = config.config_file_name
    if not path:
        return None
    parser = ConfigParser()
    parser.read(path)
    if not parser.has_option("alembic", "sqlalchemy.url"):
        return None
    return parser.get("alembic", "sqlalchemy.url")


# DATABASE_URL is how Cloud Run and CI select a database. A caller that already
# replaced the ini URL (the pytest fixture points at edzul_learn_test) must win.
database_url = os.environ.get("DATABASE_URL")
current_url = config.get_main_option("sqlalchemy.url")
if database_url and current_url == _ini_sqlalchemy_url():
    if database_url.startswith("postgresql://"):
        database_url = "postgresql+psycopg://" + database_url[len("postgresql://") :]
    config.set_main_option("sqlalchemy.url", database_url)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(url=url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
