"""Application configuration.

Configuration is loaded from environment variables via pydantic-settings.
Real secrets are never hardcoded. A development-only default exists for
``SECRET_KEY`` and is rejected outright whenever ``APP_ENV`` is ``production``.
The secret is kept as ``SecretStr`` so that it is never rendered into logs
or API responses by accident.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

SERVICE_NAME = "regulaflow-api"
API_VERSION = "0.1.0"

_DEVELOPMENT_DEFAULT_SECRET = "dev-only-insecure-secret-key"
_KNOWN_PLACEHOLDER_SECRETS = frozenset(
    {
        _DEVELOPMENT_DEFAULT_SECRET,
        "",
        "replace-with-locally-generated-random-secret",
        "changeme",
        "change-me",
    }
)


class Settings(BaseSettings):
    """Runtime settings for the RegulaFlow backend."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_env: Literal["development", "production"] = "development"
    secret_key: SecretStr = SecretStr(_DEVELOPMENT_DEFAULT_SECRET)
    database_url: SecretStr = SecretStr("")
    # Optional absolute base URL embedded in the A2A Agent Card (for example
    # "https://regulaflow.example"). When empty the request's own origin is
    # used, which works for local development.
    a2a_public_base_url: str = ""

    @property
    def is_production(self) -> bool:
        """Whether the application is running with production semantics."""
        return self.app_env == "production"

    @model_validator(mode="after")
    def _reject_insecure_production_secrets(self) -> Settings:
        """Refuse to start in production with a missing or placeholder secret.

        Development may fall back to an explicitly insecure default; production
        must always receive a genuine secret through the environment.
        """

        if self.is_production:
            raw_secret = self.secret_key.get_secret_value()
            if raw_secret in _KNOWN_PLACEHOLDER_SECRETS:
                raise ValueError(
                    "SECRET_KEY must be set to a genuine secret when "
                    "APP_ENV is 'production'; placeholder and development "
                    "defaults are not permitted."
                )
            database_url = self.database_url.get_secret_value()
            if not database_url or "replace-with-db" in database_url:
                raise ValueError(
                    "DATABASE_URL must be set to a genuine "
                    "postgresql+psycopg:// connection string when APP_ENV "
                    "is 'production'."
                )
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide cached settings instance."""
    return Settings()
