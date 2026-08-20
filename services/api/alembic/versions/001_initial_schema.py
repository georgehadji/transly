"""Initial schema.

Revision ID: 001
Revises:
Create Date: 2026-07-17 21:32:12.815000

"""

from collections.abc import Sequence

import pgvector.sqlalchemy
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "users",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            default=sa.text("uuid_generate_v4()"),
        ),
        sa.Column("email", sa.String(255), nullable=False, unique=True),
        sa.Column("hashed_password", sa.String(255), nullable=False),
        sa.Column("is_active", sa.Integer, default=1),
        sa.Column("created_at", sa.DateTime(timezone=True), default=sa.func.now()),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            default=sa.func.now(),
            onupdate=sa.func.now(),
        ),
    )

    op.create_table(
        "projects",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            default=sa.text("uuid_generate_v4()"),
        ),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text),
        sa.Column("source_language", sa.String(10), default="el", nullable=False),
        sa.Column("target_language", sa.String(10), default="en", nullable=False),
        sa.Column("status", sa.String(50), default="draft", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), default=sa.func.now()),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            default=sa.func.now(),
            onupdate=sa.func.now(),
        ),
    )

    op.create_table(
        "documents",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            default=sa.text("uuid_generate_v4()"),
        ),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("filename", sa.String(500), nullable=False),
        sa.Column("original_path", sa.String(1000), nullable=False),
        sa.Column("status", sa.String(50), default="pending", nullable=False),
        sa.Column("metadata", sa.JSON, default=dict),
        sa.Column("created_at", sa.DateTime(timezone=True), default=sa.func.now()),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            default=sa.func.now(),
            onupdate=sa.func.now(),
        ),
        sa.Index("ix_documents_project_id", "project_id"),
    )

    op.create_table(
        "chapters",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            default=sa.text("uuid_generate_v4()"),
        ),
        sa.Column(
            "document_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(500)),
        sa.Column("index", sa.Integer, default=0, nullable=False),
        sa.Column("metadata", sa.JSON, default=dict),
    )

    op.create_table(
        "segments",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            default=sa.text("uuid_generate_v4()"),
        ),
        sa.Column(
            "chapter_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("chapters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source_text", sa.Text, nullable=False),
        sa.Column("target_text", sa.Text),
        sa.Column("status", sa.String(50), default="pending", nullable=False),
        sa.Column("index", sa.Integer, default=0, nullable=False),
        sa.Column("model_used", sa.String(100)),
        sa.Column("cost", sa.Integer, default=0),
        sa.Column("qa_flags", sa.JSON, default=dict),
        sa.Column("metadata", sa.JSON, default=dict),
        sa.Index("ix_segments_chapter_id_status", "chapter_id", "status"),
    )

    op.create_table(
        "glossary_entries",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            default=sa.text("uuid_generate_v4()"),
        ),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source_term", sa.String(500), nullable=False),
        sa.Column("target_term", sa.String(500), nullable=False),
        sa.Column("context", sa.Text),
        sa.Column("domain", sa.String(100)),
        sa.Column("created_at", sa.DateTime(timezone=True), default=sa.func.now()),
        sa.Index("ix_glossary_entries_project_id", "project_id"),
    )

    op.create_table(
        "translation_memory_entries",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            default=sa.text("uuid_generate_v4()"),
        ),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source_text", sa.Text, nullable=False),
        sa.Column("target_text", sa.Text, nullable=False),
        sa.Column("embedding", pgvector.sqlalchemy.Vector(1536)),
        sa.Column("model_used", sa.String(100)),
        sa.Column("approved", sa.Integer, default=0),
        sa.Column("created_at", sa.DateTime(timezone=True), default=sa.func.now()),
        sa.Index("ix_translation_memory_entries_project_id", "project_id"),
    )

    op.create_table(
        "segment_feedback",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            default=sa.text("uuid_generate_v4()"),
        ),
        sa.Column(
            "segment_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("segments.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("model_used", sa.String(100)),
        sa.Column("original_target", sa.Text),
        sa.Column("corrected_target", sa.Text),
        sa.Column("action", sa.String(50)),
        sa.Column("source_length", sa.Integer),
        sa.Column("target_length", sa.Integer),
        sa.Column("created_at", sa.DateTime(timezone=True), default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("segment_feedback")
    op.drop_table("translation_memory_entries")
    op.drop_table("glossary_entries")
    op.drop_table("segments")
    op.drop_table("chapters")
    op.drop_table("documents")
    op.drop_table("projects")
    op.drop_table("users")
