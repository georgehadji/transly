"""Project API routes."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from services.api.auth import derive_project_key, require_admin_key
from services.api.crud import create_project, get_project, list_projects
from services.shared.db import get_db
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


@router.get(
    "", response_model=list[ProjectResponse], dependencies=[Depends(require_admin_key)]
)
async def list_projects_endpoint(
    db: AsyncSession = Depends(get_db),
) -> list[ProjectResponse]:
    """List every project. Requires the admin key.

    This used to be public. Combined with GET /projects/{id}, which hands back
    a project's API key so a lost key can be recovered, that let an
    unauthenticated caller enumerate every project and then read all of its
    documents and segments. Recovery is only meant to work for someone who
    already knows the project id, so the id must not be discoverable.
    """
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
