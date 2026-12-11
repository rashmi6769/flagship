import hashlib
import secrets
from datetime import UTC, datetime, timedelta

import bcrypt
import jwt

from app.config import get_settings
from app.errors import TOKEN_EXPIRED, TOKEN_INVALID, AppError

BCRYPT_ROUNDS = 12
JWT_ALGORITHM = "HS256"
API_KEY_PREFIX_LENGTH = 8

# Pre-computed cost-12 bcrypt hash used when login email is not found so response
# timing stays close to a real password check.
DUMMY_PASSWORD_HASH = "$2b$12$dpbq3ahX/FWQqaaOmf2gsOmB6ROwFvOl7Ay/cL7ROD6a5UFhMKNZK"


def hash_api_key(raw_key: str) -> str:
    """Return the SHA-256 hex digest of a high-entropy environment API key."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def generate_api_key() -> tuple[str, str, str]:
    """Generate a random API key and return (plaintext_key, sha256_hash, prefix)."""
    raw_key = secrets.token_urlsafe(32)
    return raw_key, hash_api_key(raw_key), raw_key[:API_KEY_PREFIX_LENGTH]


def hash_password(password: str) -> str:
    """Hash a plaintext password with bcrypt (cost 12) and return a UTF-8 string."""
    password_bytes = password.encode("utf-8")
    if len(password) < 10 or len(password_bytes) > 72:
        raise ValueError("Password must be 10 characters to 72 bytes.")
    salt = bcrypt.gensalt(rounds=BCRYPT_ROUNDS)
    return bcrypt.hashpw(password_bytes, salt).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored bcrypt hash safely."""
    password_bytes = password.encode("utf-8")
    if len(password_bytes) > 72:
        return False
    try:
        return bcrypt.checkpw(password_bytes, password_hash.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(user_id: int, expires_delta: timedelta | None = None) -> str:
    """Create a signed HS256 JWT containing sub, iat, and exp claims."""
    settings = get_settings()
    if not settings.JWT_SECRET:
        raise RuntimeError("JWT_SECRET is not configured.")
    now = datetime.now(UTC)
    exp = now + (expires_delta or timedelta(minutes=settings.JWT_EXPIRE_MINUTES))
    payload = {"sub": str(user_id), "iat": now, "exp": exp}
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> int:
    """Verify an HS256 JWT (requiring exp and sub) and return the integer user_id."""
    settings = get_settings()
    if not settings.JWT_SECRET:
        raise AppError(status_code=401, code=TOKEN_INVALID, message="Invalid token.")
    try:
        payload = jwt.decode(
            token,
            settings.JWT_SECRET,
            algorithms=[JWT_ALGORITHM],
            options={"require": ["exp", "sub"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AppError(status_code=401, code=TOKEN_EXPIRED, message="Token expired.") from exc
    except jwt.InvalidTokenError as exc:
        raise AppError(status_code=401, code=TOKEN_INVALID, message="Invalid token.") from exc

    sub = payload.get("sub")
    if sub is None:
        raise AppError(status_code=401, code=TOKEN_INVALID, message="Invalid token.")
    try:
        return int(sub)
    except (TypeError, ValueError) as exc:
        raise AppError(status_code=401, code=TOKEN_INVALID, message="Invalid token.") from exc
