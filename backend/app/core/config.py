"""Application settings, loaded from environment variables / backend .env."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration. Defaults are for local development only."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "postgresql+psycopg2://civictrack:civictrack@localhost:5432/civictrack"
    jwt_secret: str = "change-me-local-dev-secret"
    jwt_expire_minutes: int = 480
    cors_origins: str = "http://localhost:5173"
    upload_dir: str = "uploads"
    max_image_mb: int = 5
    duplicate_radius_meters: int = 50
    sla_check_interval_minutes: int = 15
    enable_scheduler: bool = True

    @property
    def cors_origin_list(self) -> list[str]:
        """CORS origins as a list (comma-separated in the environment).

        A ``*`` entry is dropped: the API allows credentials, and a
        wildcard origin with credentials would let any site make
        authenticated requests (plan Section 10.7). Configure explicit
        origins instead.
        """
        return [
            origin.strip()
            for origin in self.cors_origins.split(",")
            if origin.strip() and origin.strip() != "*"
        ]


@lru_cache
def get_settings() -> Settings:
    """Return the cached application settings."""
    return Settings()
