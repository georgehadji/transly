"""Glossary API routes."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from services.api.auth import require_project_key
from services.api.crud import (
    create_glossary_entry,
    delete_glossary_entry,
    get_glossary_entry,
    get_project,
    list_glossary_entries,
)
from services.shared.db import get_db
from services.shared.schemas import GlossaryEntryCreate, GlossaryEntryResponse

router = APIRouter(
    prefix="/projects/{project_id}/glossary",
    tags=["glossary"],
    dependencies=[Depends(require_project_key)],
)


@router.post(
    "", response_model=GlossaryEntryResponse, status_code=status.HTTP_201_CREATED
)
async def create_entry(
    project_id: UUID,
    data: GlossaryEntryCreate,
    db: AsyncSession = Depends(get_db),
) -> GlossaryEntryResponse:
    project = await get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    entry = await create_glossary_entry(db, project_id, data)
    return GlossaryEntryResponse.model_validate(entry)


@router.get("", response_model=list[GlossaryEntryResponse])
async def list_entries(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
) -> list[GlossaryEntryResponse]:
    project = await get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    entries = await list_glossary_entries(db, project_id)
    return [GlossaryEntryResponse.model_validate(e) for e in entries]


@router.delete("/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_entry(
    project_id: UUID,
    entry_id: UUID,
    db: AsyncSession = Depends(get_db),
):
    project = await get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    entry = await get_glossary_entry(db, entry_id)
    if not entry or entry.project_id != project_id:
        raise HTTPException(status_code=404, detail="Entry not found")

    await delete_glossary_entry(db, entry_id)
    return None
