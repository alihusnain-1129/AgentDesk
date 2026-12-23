"""Alembic environment: migrations run against DATABASE_URL using the application's models."""
from alembic import context

from app import models  # noqa: F401 - registers the tables
from app.db import Base, engine

target_metadata = Base.metadata


def run_migrations_online() -> None:
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
