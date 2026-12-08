from fastapi import APIRouter, Request, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.config import get_settings
from app.deps import CurrentUser, DbSession
from app.errors import EMAIL_TAKEN, INVALID_CREDENTIALS, AppError
from app.logging_config import user_id_ctx
from app.models import User
from app.ratelimit import check_login_rate_limit
from app.schemas import LoginRequest, RegisterRequest, TokenResponse, UserResponse
from app.security import (
    DUMMY_PASSWORD_HASH,
    create_access_token,
    hash_password,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", status_code=201, response_model=UserResponse)
def register(
    payload: RegisterRequest,
    response: Response,
    db: DbSession,
) -> User:
    """Register a new dashboard user with a unique case-insensitive email."""
    normalized_email = str(payload.email).strip().lower()

    existing = db.scalar(select(User).where(func.lower(User.email) == normalized_email))
    if existing is not None:
        raise AppError(
            status_code=409,
            code=EMAIL_TAKEN,
            message="An account with this email already exists.",
        )

    user = User(
        email=normalized_email,
        password_hash=hash_password(payload.password),
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise AppError(
            status_code=409,
            code=EMAIL_TAKEN,
            message="An account with this email already exists.",
        ) from exc

    db.refresh(user)
    user_id_ctx.set(user.id)
    response.headers["Cache-Control"] = "no-store"
    return user


@router.post("/login", response_model=TokenResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: DbSession,
) -> TokenResponse:
    """Authenticate with email and password and return a short-lived JWT."""
    check_login_rate_limit(request)

    normalized_email = str(payload.email).strip().lower()
    user = db.scalar(select(User).where(func.lower(User.email) == normalized_email))

    # Always run bcrypt check (even against a dummy hash) so timing does not leak existence.
    target_hash = user.password_hash if user is not None else DUMMY_PASSWORD_HASH
    password_ok = verify_password(payload.password, target_hash)

    if user is None or not password_ok:
        raise AppError(
            status_code=401,
            code=INVALID_CREDENTIALS,
            message="Invalid email or password.",
        )

    user_id_ctx.set(user.id)
    settings = get_settings()
    token = create_access_token(user.id)
    response.headers["Cache-Control"] = "no-store"
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        expires_in=settings.JWT_EXPIRE_MINUTES * 60,
    )


@router.get("/me", response_model=UserResponse)
def me(
    response: Response,
    current_user: CurrentUser,
) -> User:
    """Return the currently authenticated dashboard user."""
    response.headers["Cache-Control"] = "no-store"
    return current_user
