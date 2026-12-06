import os

from alembic import context
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from app.industrial.tables import metadata


def run_migrations():
    # The application DSN is deliberately insufficient to run migrations.
    engine = create_engine(
        os.environ["INDUSTRIAL_MIGRATION_URL"], poolclass=NullPool, hide_parameters=True
    )
    try:
        with engine.connect() as connection:
            context.configure(
                connection=connection, target_metadata=metadata, include_schemas=True
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


run_migrations()
