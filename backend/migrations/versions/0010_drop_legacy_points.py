"""Remove unused columns after all API replicas have stopped referencing them.

Downgrade restores the previous schema and a generic instruction, not discarded addresses.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column("events", "pickup_point")
    op.drop_column("events", "meeting_point")


def downgrade() -> None:
    op.add_column(
        "events",
        sa.Column(
            "meeting_point",
            JSONB(),
            nullable=False,
            server_default=sa.text("""'{"address": "См. инструкцию для участников"}'::jsonb"""),
        ),
    )
    op.add_column("events", sa.Column("pickup_point", JSONB(), nullable=True))
