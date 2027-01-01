"""Index segment_feedback.project_id, which the dashboard filters on.

Revision ID: 003
Revises: 002
Create Date: 2027-01-01 12:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "003"
down_revision: str | None = "002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index("ix_segment_feedback_project_id", "segment_feedback", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_segment_feedback_project_id", "segment_feedback")
