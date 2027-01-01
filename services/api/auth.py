"""Authentication dependencies for project-scoped routes."""

import hmac
from uuid import UUID

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from services.shared.config import settings

security = HTTPBearer(auto_error=False)


def derive_project_key(project_id: UUID) -> str:
    """Derive a stable project-level API key from the project ID and secret."""
    digest = hmac.new(
        settings.secret_key.encode("utf-8"),
        str(project_id).encode("utf-8"),
        "sha256",
    ).hexdigest()[:32]
    return f"transly_{project_id}_{digest}"


def verify_project_key(
    project_id: UUID,
    credentials: HTTPAuthorizationCredentials | None,
) -> None:
    """Verify that the bearer token matches the expected project key."""
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Authorization header",
            headers={"WWW-Authenticate": "Bearer"},
        )

    expected = derive_project_key(project_id)
    if not hmac.compare_digest(credentials.credentials, expected):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid project API key",
        )


async def require_admin_key(
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> None:
    """Gate routes that span every project, such as listing them.

    With no admin key configured the route is reported as absent rather than
    forbidden. Secure by default: a deployment that never sets one simply does
    not expose cross-project access, and 404 does not confirm the route exists.
    """
    if not settings.admin_api_key:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Not Found",
        )

    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Authorization header",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not hmac.compare_digest(credentials.credentials, settings.admin_api_key):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid admin API key",
        )


async def require_project_key(
    project_id: UUID,
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> None:
    """FastAPI dependency for routes that expose a project_id path parameter."""
    verify_project_key(project_id, credentials)
