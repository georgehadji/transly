"""Shared Pydantic schemas used by API and workers."""

from datetime import datetime
from enum import Enum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from services.shared.constants import SUPPORTED_LANGUAGES


class TranslationDirection(str, Enum):
    EL_TO_EN = "el_to_en"
    EN_TO_EL = "en_to_el"


class ProjectStatus(str, Enum):
    DRAFT = "draft"
    ACTIVE = "active"
    COMPLETED = "archived"


class DocumentStatus(str, Enum):
    PENDING = "pending"
    PARSING = "parsing"
    READY = "ready"
    TRANSLATING = "translating"
    REVIEWING = "reviewing"
    COMPLETED = "completed"
    FAILED = "failed"


class SegmentStatus(str, Enum):
    PENDING = "pending"
    TRANSLATED = "translated"
    QA_FLAGGED = "qa_flagged"
    APPROVED = "approved"
    REJECTED = "rejected"
    LOCKED = "locked"
    FAILED = "failed"


class ProjectCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    description: str | None = None
    source_language: str = "el"
    target_language: str = "en"

    @field_validator("source_language", "target_language")
    @classmethod
    def _validate_language(cls, value: str) -> str:
        code = value.lower().strip()
        if code not in SUPPORTED_LANGUAGES:
            allowed = ", ".join(sorted(SUPPORTED_LANGUAGES))
            raise ValueError(f"Unsupported language code '{value}'. Allowed: {allowed}")
        return code

    @field_validator("target_language")
    @classmethod
    def _validate_direction(cls, target: str, info) -> str:
        source = (info.data.get("source_language") or "el").lower().strip()
        if source == target:
            raise ValueError("Source and target languages must be different")
        return target


class ProjectResponse(ProjectCreate):
    id: UUID
    status: ProjectStatus
    created_at: datetime
    updated_at: datetime
    api_key: str | None = None

    model_config = ConfigDict(from_attributes=True)


class DocumentUploadResponse(BaseModel):
    id: UUID
    filename: str
    status: DocumentStatus
    project_id: UUID
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class Segment(BaseModel):
    id: UUID
    chapter_id: UUID
    source_text: str
    target_text: str | None = None
    status: SegmentStatus
    model_used: str | None = None
    qa_flags: dict[str, Any] | None = None
    metadata: dict[str, Any] | None = None

    model_config = ConfigDict(from_attributes=True)


class GlossaryEntryCreate(BaseModel):
    source_term: str = Field(..., min_length=1)
    target_term: str = Field(..., min_length=1)
    context: str | None = None
    domain: str | None = None


class GlossaryEntryResponse(GlossaryEntryCreate):
    id: UUID
    project_id: UUID
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
