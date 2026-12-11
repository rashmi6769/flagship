from fastapi import APIRouter, Response

from app.deps import CurrentUser, DbSession, OwnedEnvironment, OwnedProject
from app.models import Project
from app.schemas import (
    EnvironmentCreatedResponse,
    ProjectCreatedResponse,
    ProjectCreateRequest,
    ProjectResponse,
)
from app.services import flags_service

router = APIRouter(prefix="/projects", tags=["projects"])


@router.post("", status_code=201, response_model=ProjectCreatedResponse)
def create_project(
    payload: ProjectCreateRequest,
    current_user: CurrentUser,
    db: DbSession,
) -> ProjectCreatedResponse:
    """Create a project with dev and prod environments and return plaintext keys once."""
    return flags_service.create_project(db=db, owner_id=current_user.id, name=payload.name)


@router.get("", response_model=list[ProjectResponse])
def list_projects(
    current_user: CurrentUser,
    db: DbSession,
) -> list[Project]:
    """List projects owned by the current user (key prefixes only)."""
    return flags_service.list_projects(db=db, owner_id=current_user.id)


@router.get("/{project_id}", response_model=ProjectResponse)
def get_project(
    project: OwnedProject,
    db: DbSession,
) -> Project:
    """Get a single owned project with its environments (key prefixes only)."""
    return flags_service.get_project_detail(db=db, project_id=project.id)


@router.delete("/{project_id}", status_code=204)
def delete_project(
    project: OwnedProject,
    db: DbSession,
) -> Response:
    """Delete an owned project and cascade to environments, flags, and settings."""
    flags_service.delete_project(db=db, project=project)
    return Response(status_code=204)


@router.post(
    "/{project_id}/environments/{env_id}/rotate-key",
    response_model=EnvironmentCreatedResponse,
)
def rotate_environment_key(
    environment: OwnedEnvironment,
    current_user: CurrentUser,
    db: DbSession,
) -> EnvironmentCreatedResponse:
    """Rotate an environment API key, immediately invalidating the previous key."""
    return flags_service.rotate_environment_key(
        db=db,
        environment=environment,
        actor_id=current_user.id,
    )
