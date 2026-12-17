"""Remove unused columns after all API replicas have stopped referencing them.

Downgrade uses the event address for the required legacy meeting point.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column("events", "pickup_point")
    op.drop_column("events", "meeting_point")


def downgrade() -> None:
    op.add_column("events", sa.Column("meeting_point", JSONB(), nullable=True))
    op.execute("UPDATE events SET meeting_point = destination")
    op.alter_column("events", "meeting_point", nullable=False)
    op.add_column("events", sa.Column("pickup_point", JSONB(), nullable=True))
