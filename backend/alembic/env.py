"""Alembic environment. Uses the app's connection when migrations run at startup."""

from sqlalchemy import create_engine

from alembic import context
from app.core.config import get_settings
from app.database.models import Base, UTCDateTime


def render_item(kind, item, _context):
    """Keep migrations independent of application code."""
    return "sa.DateTime()" if kind == "type" and isinstance(item, UTCDateTime) else False


def run(connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        render_as_batch=True,
        render_item=render_item,
    )
    with context.begin_transaction():
        context.run_migrations()


existing = context.config.attributes.get("connection")
if existing is not None:
    run(existing)
else:
    settings = get_settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    with create_engine(settings.database_url).connect() as conn:
        run(conn)
