"""Allow inserts without meeting_point while previous API replicas still read it."""

from alembic import op
from sqlalchemy import text

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "events",
        "meeting_point",
        server_default=text("""'{"address": "См. инструкцию для участников"}'::jsonb"""),
    )


def downgrade() -> None:
    op.alter_column("events", "meeting_point", server_default=None)
