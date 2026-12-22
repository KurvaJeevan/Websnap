from alembic import context

from app.core.config import settings
from app.db import models  # noqa: F401
from app.db.session import Base, engine

target_metadata = Base.metadata


def run_migrations_online():
    with engine.connect() as conn:
        # batch mode lets SQLite alter tables; harmless on PostgreSQL
        context.configure(connection=conn, target_metadata=target_metadata, render_as_batch=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    context.configure(url=settings.database_url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    run_migrations_online()
