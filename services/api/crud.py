"""CRUD operations for database models."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from services.shared.models_db import Document, GlossaryEntry, Project
from services.shared.schemas import GlossaryEntryCreate, ProjectCreate


async def create_project(db: AsyncSession, data: ProjectCreate) -> Project:
    project = Project(
        name=data.name,
        description=data.description,
        source_language=data.source_language,
        target_language=data.target_language,
        status="draft",
    )
    db.add(project)
    await db.commit()
    await db.refresh(project)
    return project


async def get_project(db: AsyncSession, project_id: UUID) -> Project | None:
    result = await db.execute(select(Project).where(Project.id == project_id))
    return result.scalar_one_or_none()


async def list_projects(db: AsyncSession) -> list[Project]:
    result = await db.execute(select(Project).order_by(Project.created_at.desc()))
    return list(result.scalars().all())


async def create_document(
    db: AsyncSession,
    project_id: UUID,
    filename: str,
    original_path: str,
    metadata: dict | None = None,
) -> Document:
    document = Document(
        project_id=project_id,
        filename=filename,
        original_path=original_path,
        status="pending",
        # The column is mapped as metadata_; `metadata` would silently set the
        # declarative Base.metadata attribute instead of the column.
        metadata_=metadata or {},
    )
    db.add(document)
    await db.commit()
    await db.refresh(document)
    return document


async def get_document(db: AsyncSession, document_id: UUID) -> Document | None:
    result = await db.execute(select(Document).where(Document.id == document_id))
    return result.scalar_one_or_none()


async def list_documents(db: AsyncSession, project_id: UUID) -> list[Document]:
    result = await db.execute(
        select(Document)
        .where(Document.project_id == project_id)
        .order_by(Document.created_at.desc())
    )
    return list(result.scalars().all())


async def create_glossary_entry(
    db: AsyncSession, project_id: UUID, data: GlossaryEntryCreate
) -> GlossaryEntry:
    entry = GlossaryEntry(
        project_id=project_id,
        source_term=data.source_term,
        target_term=data.target_term,
        context=data.context,
        domain=data.domain,
    )
    db.add(entry)
    await db.commit()
    await db.refresh(entry)
    return entry


async def get_glossary_entry(db: AsyncSession, entry_id: UUID) -> GlossaryEntry | None:
    result = await db.execute(select(GlossaryEntry).where(GlossaryEntry.id == entry_id))
    return result.scalar_one_or_none()


async def list_glossary_entries(
    db: AsyncSession, project_id: UUID
) -> list[GlossaryEntry]:
    result = await db.execute(
        select(GlossaryEntry)
        .where(GlossaryEntry.project_id == project_id)
        .order_by(GlossaryEntry.source_term)
    )
    return list(result.scalars().all())


async def delete_glossary_entry(db: AsyncSession, entry_id: UUID) -> bool:
    result = await db.execute(select(GlossaryEntry).where(GlossaryEntry.id == entry_id))
    entry = result.scalar_one_or_none()
    if not entry:
        return False
    await db.delete(entry)
    await db.commit()
    return True
