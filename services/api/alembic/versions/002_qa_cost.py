"""Add Segment.qa_cost for QA judge spend attribution.

Revision ID: 002
Revises: 001
Create Date: 2026-07-20 12:00:00.000000

QA runs two LLM judges per segment; on a 10,581-segment book that is ~21,000
uncounted calls. Reported cost was therefore systematically understated. Keep
translation spend (`cost`) answerable separately from QA spend (`qa_cost`).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "002"
down_revision: str | None = "001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "segments",
        sa.Column("qa_cost", sa.Integer, nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("segments", "qa_cost")
