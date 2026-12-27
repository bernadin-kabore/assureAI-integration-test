"""Runtime configuration, read from environment variables."""

import os
from dataclasses import dataclass

_DEV_SECRET = "dev-only-secret-not-for-production-use"  # noqa: S105  (rejected in production)


@dataclass(frozen=True)
class Settings:
    env: str
    database_url: str
    secret_key: str
    token_ttl_seconds: int

    @property
    def is_production(self) -> bool:
        return self.env == "production"


def load_settings() -> Settings:
    env = os.environ.get("SHOP_ENV", "development")
    secret = os.environ.get("SHOP_SECRET_KEY", "")
    if env == "production":
        if len(secret) < 32:
            raise RuntimeError("SHOP_SECRET_KEY must be set to at least 32 characters in production")
    elif not secret:
        secret = _DEV_SECRET
    return Settings(
        env=env,
        database_url=os.environ.get("SHOP_DATABASE_URL", "sqlite:///./shop.db"),
        secret_key=secret,
        token_ttl_seconds=int(os.environ.get("SHOP_TOKEN_TTL_SECONDS", "3600")),
    )


settings = load_settings()
