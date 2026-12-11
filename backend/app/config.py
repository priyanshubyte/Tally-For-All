import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    database_url: str = os.environ.get("DATABASE_URL", "")
    jwt_secret: str = os.environ.get("JWT_SECRET", "")
    valkey_url: str = os.environ.get("VALKEY_URL", "redis://valkey:6379/0")
    public_url: str = os.environ.get("PUBLIC_URL", "http://localhost:8720")
    # Test-only escape hatch so webhook delivery can be exercised on a private network.
    allow_private_webhooks: bool = os.environ.get("ALLOW_PRIVATE_WEBHOOKS", "") == "1"
    pair_limit_per_minute: int = int(os.environ.get("PAIR_LIMIT_PER_MINUTE", "10"))
    rate_limit_per_minute: int = int(os.environ.get("RATE_LIMIT_PER_MINUTE", "300"))


settings = Settings()

CONNECTOR_LATEST_VERSION = "0.1.0"
ONLINE_SECONDS = 90
