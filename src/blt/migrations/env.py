"""Alembic environment. Driven by blt.api.migrate (no alembic.ini): the
URL comes from BLT_DATABASE_URL, the target schema from blt.api.models."""

from alembic import context
from sqlalchemy import create_engine
from sqlmodel import SQLModel

import blt.api.infrastructure  # noqa: F401  (common.server, common.server_check)
import blt.api.jobs  # noqa: F401  (and the common tables)
import blt.api.models  # noqa: F401  (registers Commvault's tables on SQLModel.metadata)
import blt.api.rubrik  # noqa: F401  (and Rubrik's)
import blt.api.snowflake  # noqa: F401  (common.mirror_run, common.mirror_run_table)
import blt.api.sources  # noqa: F401
from blt.api.mirror import not_in_models
from blt.api.settings import ApiSettings

target_metadata = SQLModel.metadata


def run_migrations_online() -> None:
    engine = create_engine(ApiSettings().database_url.get_secret_value())  # type: ignore[call-arg]
    with engine.connect() as connection:
        # Each product has its own schema, so autogenerate must look
        # beyond public.
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_schemas=True,
            # row_changed_at is Postgres's own (migration b5d1e8f3a7c4).
            include_object=not_in_models,
        )
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


run_migrations_online()
