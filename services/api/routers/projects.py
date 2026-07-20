"""Project API routes."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from services.api.auth import derive_project_key
from services.api.crud import create_project, get_project, list_projects
from services.api.database import get_db
from services.shared.schemas import ProjectCreate, ProjectResponse

router = APIRouter(prefix="/projects", tags=["projects"])


def _project_with_key(project) -> ProjectResponse:
    """Build a ProjectResponse that includes the derived API key."""
    response = ProjectResponse.model_validate(project)
    response.api_key = derive_project_key(project.id)
    return response


@router.post("", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
async def create_project_endpoint(
    data: ProjectCreate, db: AsyncSession = Depends(get_db)
) -> ProjectResponse:
    project = await create_project(db, data)
    return _project_with_key(project)


@router.get("", response_model=list[ProjectResponse])
async def list_projects_endpoint(db: AsyncSession = Depends(get_db)) -> list[ProjectResponse]:
    projects = await list_projects(db)
    return [ProjectResponse.model_validate(p) for p in projects]


@router.get("/{project_id}", response_model=ProjectResponse)
async def get_project_endpoint(
    project_id: UUID, db: AsyncSession = Depends(get_db)
) -> ProjectResponse:
    project = await get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return _project_with_key(project)
