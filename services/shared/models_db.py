"""SQLAlchemy ORM models.

Shared kernel, not model-routing config - services/shared/models.py holds
LLM model ids/pricing/routing, an unrelated concern that happens to share a
word. Named models_db.py to keep the two apart.
"""

import uuid
from datetime import datetime, timezone

from pgvector.sqlalchemy import Vector
from sqlalchemy import JSON, Column, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID

from services.shared.db import Base


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email = Column(String(255), unique=True, nullable=False)
    hashed_password = Column(String(255), nullable=False)
    is_active = Column(Integer, default=1)
    created_at = Column(DateTime(timezone=True), default=now_utc)
    updated_at = Column(DateTime(timezone=True), default=now_utc, onupdate=now_utc)


class Project(Base):
    __tablename__ = "projects"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String(255), nullable=False)
    description = Column(Text)
    source_language = Column(String(10), default="el", nullable=False)
    target_language = Column(String(10), default="en", nullable=False)
    status = Column(String(50), default="draft", nullable=False)
    created_at = Column(DateTime(timezone=True), default=now_utc)
    updated_at = Column(DateTime(timezone=True), default=now_utc, onupdate=now_utc)


class Document(Base):
    __tablename__ = "documents"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id = Column(
        UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    filename = Column(String(500), nullable=False)
    original_path = Column(String(1000), nullable=False)
    status = Column(String(50), default="pending", nullable=False)
    metadata_ = Column("metadata", JSON, default=dict)
    created_at = Column(DateTime(timezone=True), default=now_utc)
    updated_at = Column(DateTime(timezone=True), default=now_utc, onupdate=now_utc)


class Chapter(Base):
    __tablename__ = "chapters"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    document_id = Column(
        UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    title = Column(String(500))
    index = Column(Integer, default=0, nullable=False)
    metadata_ = Column("metadata", JSON, default=dict)


class Segment(Base):
    __tablename__ = "segments"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    chapter_id = Column(
        UUID(as_uuid=True),
        ForeignKey("chapters.id", ondelete="CASCADE"),
        nullable=False,
    )
    source_text = Column(Text, nullable=False)
    target_text = Column(Text)
    status = Column(String(50), default="pending", nullable=False)
    index = Column(Integer, default=0, nullable=False)
    model_used = Column(String(100))
    cost = Column(Integer, default=0)  # cost in milli-cents for precision
    qa_cost = Column(Integer, default=0)  # QA judge spend, milli-cents, kept
    # separate from `cost` so "what did translation cost" stays answerable
    qa_flags = Column(JSON, default=dict)
    metadata_ = Column("metadata", JSON, default=dict)

    __table_args__ = (Index("ix_segments_chapter_id_status", "chapter_id", "status"),)


class GlossaryEntry(Base):
    __tablename__ = "glossary_entries"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id = Column(
        UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source_term = Column(String(500), nullable=False)
    target_term = Column(String(500), nullable=False)
    context = Column(Text)
    domain = Column(String(100))
    created_at = Column(DateTime(timezone=True), default=now_utc)


class TranslationMemoryEntry(Base):
    __tablename__ = "translation_memory_entries"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id = Column(
        UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source_text = Column(Text, nullable=False)
    target_text = Column(Text, nullable=False)
    embedding = Column(Vector(1536))
    model_used = Column(String(100))
    approved = Column(Integer, default=0)
    created_at = Column(DateTime(timezone=True), default=now_utc)


class SegmentFeedback(Base):
    __tablename__ = "segment_feedback"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    segment_id = Column(
        UUID(as_uuid=True),
        ForeignKey("segments.id", ondelete="CASCADE"),
        nullable=False,
    )
    project_id = Column(
        UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    model_used = Column(String(100))
    original_target = Column(Text)
    corrected_target = Column(Text)
    action = Column(String(50))  # approve, edit, reject
    source_length = Column(Integer)
    target_length = Column(Integer)
    created_at = Column(DateTime(timezone=True), default=now_utc)
