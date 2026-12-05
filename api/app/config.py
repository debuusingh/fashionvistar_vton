"""
All configuration comes from environment variables (or a local .env file).
Nothing secret is ever hardcoded here. See .env.example for the full list.
"""

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _list(value: str | None) -> list[str]:
    return [v.strip() for v in (value or "").split(",") if v.strip()]


@dataclass(frozen=True)
class Settings:
    env: str = field(default_factory=lambda: os.getenv("APP_ENV", "development"))

    db_host: str = field(default_factory=lambda: os.getenv("DB_HOST", "localhost"))
    db_port: int = field(default_factory=lambda: int(os.getenv("DB_PORT", "3306")))
    db_user: str | None = field(default_factory=lambda: os.getenv("DB_USER"))
    db_password: str | None = field(default_factory=lambda: os.getenv("DB_PASSWORD"))
    db_name: str | None = field(default_factory=lambda: os.getenv("DB_NAME"))
    db_connect_timeout: int = field(default_factory=lambda: int(os.getenv("DB_CONNECT_TIMEOUT", "10")))

    jwt_secret: str = field(default_factory=lambda: os.getenv("JWT_SECRET_KEY", ""))
    google_client_id: str | None = field(default_factory=lambda: os.getenv("GOOGLE_CLIENT_ID"))
    facebook_app_id: str | None = field(default_factory=lambda: os.getenv("FACEBOOK_APP_ID"))
    facebook_app_secret: str | None = field(default_factory=lambda: os.getenv("FACEBOOK_APP_SECRET"))

    # Comma-separated list of sites allowed to call the API from a browser.
    # An empty value (e.g. a blank field on Render) means "allow all" rather than
    # silently blocking the website.
    cors_origins: list[str] = field(default_factory=lambda: _list(os.getenv("CORS_ORIGINS")) or ["*"])

    # Public base URL of this API, used to turn stored media paths into
    # absolute image URLs. Leave empty to use the URL of each request.
    public_base_url: str = field(default_factory=lambda: os.getenv("PUBLIC_BASE_URL", "").rstrip("/"))

    media_dir: Path = field(default_factory=lambda: Path(os.getenv("MEDIA_DIR", str(BASE_DIR / "media"))))

    @property
    def is_production(self) -> bool:
        return self.env == "production"


settings = Settings()

if not settings.jwt_secret:
    if settings.is_production:
        raise RuntimeError("JWT_SECRET_KEY must be set when APP_ENV=production")
    object.__setattr__(settings, "jwt_secret", "dev-only-not-secret")
