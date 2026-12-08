from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_ROOT_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"

KNOWN_EXAMPLE_JWT_SECRETS = frozenset(
    {
        "replace-with-local-dev-secret-at-least-32-characters-long",
        "ci-only-secret-ci-only-secret-ci-only-secret",
        "changeme",
        "secret",
    }
)


class Settings(BaseSettings):
    """Typed application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=str(_ROOT_ENV_FILE) if _ROOT_ENV_FILE.exists() else None,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    ENVIRONMENT: Literal["local", "test", "production"] = "local"
    DATABASE_URL: str = ""
    REDIS_URL: str = ""
    JWT_SECRET: str = ""
    JWT_EXPIRE_MINUTES: int = 60
    ALLOWED_ORIGINS: str = "http://localhost:5173"
    LOGIN_RATE_LIMIT: int = 5
    EVALUATE_RATE_LIMIT: int = 6000
    CACHE_ENABLED: bool = True

    @model_validator(mode="after")
    def validate_production_secret(self) -> "Settings":
        """Refuse to start in production if JWT_SECRET is missing, short, or an example."""
        if self.ENVIRONMENT == "production":
            secret = self.JWT_SECRET.strip()
            if (
                not secret
                or len(secret.encode("utf-8")) < 32
                or secret in KNOWN_EXAMPLE_JWT_SECRETS
                or secret.startswith("replace-with-")
            ):
                raise ValueError(
                    "JWT_SECRET must be set to a random value of at least 32 characters "
                    "in production."
                )
        return self

    @property
    def allowed_origins_list(self) -> list[str]:
        """Return configured CORS origins as a cleaned list."""
        return [origin.strip() for origin in self.ALLOWED_ORIGINS.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
