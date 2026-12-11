from fastapi import APIRouter, Query, Response

from app.deps import CurrentUser, DbSession, OwnedFlag, OwnedProject
from app.models import Flag, FlagSetting
from app.schemas import (
    FlagCreateRequest,
    FlagResponse,
    FlagSettingResponse,
    FlagSettingUpdateRequest,
    FlagUpdateRequest,
    PaginatedFlagsResponse,
)
from app.services import flags_service

router = APIRouter(tags=["flags"])


@router.post("/projects/{project_id}/flags", status_code=201, response_model=FlagResponse)
def create_flag(
    project: OwnedProject,
    payload: FlagCreateRequest,
    current_user: CurrentUser,
    db: DbSession,
) -> Flag:
    """Create a flag inside an owned project with default settings per environment."""
    return flags_service.create_flag(
        db=db,
        project=project,
        actor_id=current_user.id,
        payload=payload,
    )


@router.get("/projects/{project_id}/flags", response_model=PaginatedFlagsResponse)
def list_flags(
    project: OwnedProject,
    db: DbSession,
    q: str | None = Query(default=None, max_length=100),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> PaginatedFlagsResponse:
    """List flags in an owned project with optional search and pagination."""
    return flags_service.list_flags(
        db=db,
        project_id=project.id,
        q=q,
        page=page,
        page_size=page_size,
    )


@router.get("/flags/{flag_id}", response_model=FlagResponse)
def get_flag(
    flag: OwnedFlag,
    db: DbSession,
) -> Flag:
    """Return a single owned flag and its per-environment settings."""
    return flags_service.get_flag_with_settings(db=db, flag_id=flag.id)


@router.patch("/flags/{flag_id}", response_model=FlagResponse)
def update_flag(
    flag: OwnedFlag,
    payload: FlagUpdateRequest,
    current_user: CurrentUser,
    db: DbSession,
) -> Flag:
    """Update an owned flag's description and/or default_value."""
    return flags_service.update_flag(
        db=db,
        flag=flag,
        actor_id=current_user.id,
        payload=payload,
    )


@router.delete("/flags/{flag_id}", status_code=204)
def delete_flag(
    flag: OwnedFlag,
    current_user: CurrentUser,
    db: DbSession,
) -> Response:
    """Delete an owned flag and its settings."""
    flags_service.delete_flag(db=db, flag=flag, actor_id=current_user.id)
    return Response(status_code=204)


@router.patch("/flags/{flag_id}/settings/{env_id}", response_model=FlagSettingResponse)
def update_flag_setting(
    flag: OwnedFlag,
    env_id: int,
    payload: FlagSettingUpdateRequest,
    current_user: CurrentUser,
    db: DbSession,
) -> FlagSetting:
    """Update a flag setting for an environment with optimistic version checking."""
    return flags_service.update_flag_setting(
        db=db,
        flag=flag,
        env_id=env_id,
        actor_id=current_user.id,
        payload=payload,
    )
