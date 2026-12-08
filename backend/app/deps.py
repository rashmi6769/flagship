from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import TOKEN_INVALID, AppError
from app.logging_config import user_id_ctx
from app.models import User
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
