from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.errors import FLAG_KEY_TAKEN, NOT_FOUND, VERSION_CONFLICT, AppError
from app.models import Environment, Flag, FlagSetting, Project
from app.schemas import (
    EnvironmentCreatedResponse,
    FlagCreateRequest,
    FlagSettingUpdateRequest,
    FlagUpdateRequest,
    PaginatedFlagsResponse,
    ProjectCreatedResponse,
)
from app.security import generate_api_key


def _escape_like(term: str) -> str:
    """Escape SQL LIKE wildcard characters so user search input is matched literally."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def create_project(db: Session, owner_id: int, name: str) -> ProjectCreatedResponse:
    """Create a project plus dev and prod environments in a single transaction."""
    project = Project(owner_id=owner_id, name=name)
    db.add(project)
    db.flush()

    created_envs: list[EnvironmentCreatedResponse] = []
    for env_name in ("dev", "prod"):
        raw_key, key_hash, key_prefix = generate_api_key()
        env = Environment(
            project_id=project.id,
            name=env_name,
            api_key_hash=key_hash,
            api_key_prefix=key_prefix,
        )
        db.add(env)
        db.flush()
        created_envs.append(
            EnvironmentCreatedResponse(
                id=env.id,
                name=env.name,
                api_key=raw_key,
                api_key_prefix=env.api_key_prefix,
                created_at=env.created_at,
            )
        )

    db.commit()
    db.refresh(project)
    return ProjectCreatedResponse(
        id=project.id,
        name=project.name,
        created_at=project.created_at,
        environments=created_envs,
    )


def list_projects(db: Session, owner_id: int) -> list[Project]:
    """Return all projects owned by owner_id with their environments."""
    stmt = (
        select(Project)
        .where(Project.owner_id == owner_id)
        .options(selectinload(Project.environments))
        .order_by(Project.id.desc())
    )
    projects = list(db.scalars(stmt).all())
    for project in projects:
        project.environments.sort(key=lambda env: env.id)
    return projects


def get_project_detail(db: Session, project_id: int) -> Project:
    """Load a project with its environments ordered consistently."""
    stmt = (
        select(Project).where(Project.id == project_id).options(selectinload(Project.environments))
    )
    project = db.scalar(stmt)
    if project is None:
        raise AppError(status_code=404, code=NOT_FOUND, message="Project not found.")
    project.environments.sort(key=lambda env: env.id)
    return project


def delete_project(db: Session, project: Project) -> None:
    """Delete a project (database CASCADE removes environments, flags, and settings)."""
    db.delete(project)
    db.commit()


def rotate_environment_key(
    db: Session,
    environment: Environment,
    actor_id: int,
) -> EnvironmentCreatedResponse:
    """Replace an environment's API key hash and return the new plaintext key once."""
    del actor_id  # Used in M4 when audit_log writing is added here.
    raw_key, key_hash, key_prefix = generate_api_key()
    environment.api_key_hash = key_hash
    environment.api_key_prefix = key_prefix

    # TODO(M4): write audit_log row (action="key_rotated") in this same transaction.
    db.commit()
    db.refresh(environment)
    return EnvironmentCreatedResponse(
        id=environment.id,
        name=environment.name,
        api_key=raw_key,
        api_key_prefix=environment.api_key_prefix,
        created_at=environment.created_at,
    )


def get_flag_with_settings(db: Session, flag_id: int) -> Flag:
    """Load a flag along with its per-environment settings ordered by environment_id."""
    stmt = select(Flag).where(Flag.id == flag_id).options(selectinload(Flag.settings))
    flag = db.scalar(stmt)
    if flag is None:
        raise AppError(status_code=404, code=NOT_FOUND, message="Flag not found.")
    flag.settings.sort(key=lambda setting: setting.environment_id)
    return flag


def create_flag(
    db: Session,
    project: Project,
    actor_id: int,
    payload: FlagCreateRequest,
) -> Flag:
    """Create a flag and default settings for every environment in one transaction."""
    del actor_id  # Used in M4 when audit_log writing is added here.
    existing = db.scalar(select(Flag).where(Flag.project_id == project.id, Flag.key == payload.key))
    if existing is not None:
        raise AppError(
            status_code=409,
            code=FLAG_KEY_TAKEN,
            message="A flag with this key already exists in this project.",
        )

    flag = Flag(
        project_id=project.id,
        key=payload.key,
        description=payload.description,
        default_value=payload.default_value,
    )
    db.add(flag)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise AppError(
            status_code=409,
            code=FLAG_KEY_TAKEN,
            message="A flag with this key already exists in this project.",
        ) from exc

    environments = list(
        db.scalars(
            select(Environment).where(Environment.project_id == project.id).order_by(Environment.id)
        ).all()
    )
    for env in environments:
        db.add(
            FlagSetting(
                flag_id=flag.id,
                environment_id=env.id,
                enabled=False,
                rollout_percent=Decimal("100.00"),
                rules=[],
                version=1,
            )
        )

    # TODO(M4): write audit_log row (action="created") in this same transaction.
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise AppError(
            status_code=409,
            code=FLAG_KEY_TAKEN,
            message="A flag with this key already exists in this project.",
        ) from exc

    return get_flag_with_settings(db, flag.id)


def list_flags(
    db: Session,
    project_id: int,
    q: str | None,
    page: int,
    page_size: int,
) -> PaginatedFlagsResponse:
    """Return a paginated, optionally searched list of flags for a project."""
    filters = [Flag.project_id == project_id]
    if q is not None and q.strip():
        pattern = f"%{_escape_like(q.strip())}%"
        filters.append(
            or_(
                Flag.key.ilike(pattern, escape="\\"),
                Flag.description.ilike(pattern, escape="\\"),
            )
        )

    total = db.scalar(select(func.count()).select_from(Flag).where(*filters)) or 0
    offset = (page - 1) * page_size
    items = list(
        db.scalars(
            select(Flag)
            .where(*filters)
            .options(selectinload(Flag.settings))
            .order_by(Flag.id.desc())
            .offset(offset)
            .limit(page_size)
        ).all()
    )
    for flag in items:
        flag.settings.sort(key=lambda setting: setting.environment_id)

    return PaginatedFlagsResponse(
        items=items,  # type: ignore[arg-type]
        total=int(total),
        page=page,
        page_size=page_size,
    )


def update_flag(
    db: Session,
    flag: Flag,
    actor_id: int,
    payload: FlagUpdateRequest,
) -> Flag:
    """Update a flag's description and/or default value in one transaction."""
    del actor_id  # Used in M4 when audit_log writing is added here.
    if payload.description is not None:
        flag.description = payload.description
    if payload.default_value is not None:
        flag.default_value = payload.default_value

    # TODO(M4): write audit_log row (action="updated") in this same transaction.
    db.commit()
    return get_flag_with_settings(db, flag.id)


def delete_flag(db: Session, flag: Flag, actor_id: int) -> None:
    """Delete a flag and its settings (audit row added here in M4 before delete)."""
    del actor_id  # Used in M4 when audit_log writing is added here.
    # TODO(M4): write audit_log row (action="deleted") in this same transaction.
    db.delete(flag)
    db.commit()


def update_flag_setting(
    db: Session,
    flag: Flag,
    env_id: int,
    actor_id: int,
    payload: FlagSettingUpdateRequest,
) -> FlagSetting:
    """Update a per-environment flag setting with optimistic version locking."""
    del actor_id  # Used in M4 when audit_log writing is added here.
    setting = db.scalar(
        select(FlagSetting).where(
            FlagSetting.flag_id == flag.id,
            FlagSetting.environment_id == env_id,
        )
    )
    if setting is None:
        raise AppError(status_code=404, code=NOT_FOUND, message="Flag setting not found.")

    if setting.version != payload.expected_version:
        raise AppError(
            status_code=409,
            code=VERSION_CONFLICT,
            message="This flag setting was modified by someone else.",
        )

    now = datetime.now(UTC)
    values_to_update: dict[str, Any] = {
        "version": FlagSetting.version + 1,
        "updated_at": now,
    }
    if payload.enabled is not None:
        values_to_update["enabled"] = payload.enabled
    if payload.rollout_percent is not None:
        values_to_update["rollout_percent"] = payload.rollout_percent
    if payload.rules is not None:
        values_to_update["rules"] = [rule.model_dump() for rule in payload.rules]

    result = db.execute(
        update(FlagSetting)
        .where(
            FlagSetting.id == setting.id,
            FlagSetting.version == payload.expected_version,
        )
        .values(**values_to_update)
    )
    if result.rowcount != 1:
        db.rollback()
        raise AppError(
            status_code=409,
            code=VERSION_CONFLICT,
            message="This flag setting was modified by someone else.",
        )

    # TODO(M4): write audit_log row (action="updated") in this same transaction,
    # then delete Redis cache key flag:{env_id}:{flag.key} after commit.
    db.commit()
    db.refresh(setting)
    return setting
