from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import NOT_FOUND, TOKEN_INVALID, AppError
from app.logging_config import user_id_ctx
from app.models import Environment, Flag, Project, User
from app.security import decode_access_token

DbSession = Annotated[Session, Depends(get_db)]


def get_current_user(request: Request, db: DbSession) -> User:
    """Authenticate a dashboard request using an Authorization: Bearer <token> header."""
    auth_header = request.headers.get("Authorization")
    if not auth_header or not auth_header.startswith("Bearer "):
        raise AppError(status_code=401, code=TOKEN_INVALID, message="Authentication required.")

    token = auth_header.removeprefix("Bearer ").strip()
    if not token:
        raise AppError(status_code=401, code=TOKEN_INVALID, message="Authentication required.")

    user_id = decode_access_token(token)
    user = db.get(User, user_id)
    if user is None:
        raise AppError(status_code=401, code=TOKEN_INVALID, message="Invalid token.")

    user_id_ctx.set(user.id)
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_owned_project(
    project_id: int,
    current_user: CurrentUser,
    db: DbSession,
) -> Project:
    """Return a project owned by current_user or raise 404 (never 403)."""
    project = db.scalar(
        select(Project).where(Project.id == project_id, Project.owner_id == current_user.id)
    )
    if project is None:
        raise AppError(status_code=404, code=NOT_FOUND, message="Project not found.")
    return project


OwnedProject = Annotated[Project, Depends(get_owned_project)]


def get_owned_environment(
    project_id: int,
    env_id: int,
    current_user: CurrentUser,
    db: DbSession,
) -> Environment:
    """Return an environment in a project owned by current_user or raise 404."""
    project = get_owned_project(project_id, current_user, db)
    environment = db.scalar(
        select(Environment).where(
            Environment.id == env_id,
            Environment.project_id == project.id,
        )
    )
    if environment is None:
        raise AppError(status_code=404, code=NOT_FOUND, message="Environment not found.")
    return environment


OwnedEnvironment = Annotated[Environment, Depends(get_owned_environment)]


def get_owned_flag(
    flag_id: int,
    current_user: CurrentUser,
    db: DbSession,
) -> Flag:
    """Return a flag belonging to a project owned by current_user or raise 404."""
    flag = db.scalar(
        select(Flag)
        .join(Project, Flag.project_id == Project.id)
        .where(Flag.id == flag_id, Project.owner_id == current_user.id)
    )
    if flag is None:
        raise AppError(status_code=404, code=NOT_FOUND, message="Flag not found.")
    return flag


OwnedFlag = Annotated[Flag, Depends(get_owned_flag)]
