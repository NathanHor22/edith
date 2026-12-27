"""Runtime settings. Secrets come from the environment only; nothing has a default secret."""

from __future__ import annotations

import os
from dataclasses import dataclass
from urllib.parse import urlsplit


class ConfigError(RuntimeError):
    pass


@dataclass(frozen=True)
class Settings:
    database_path: str
    # Root secret for deriving per-assignment device keys and the package signing key.
    master_secret: bytes
    # Bootstrap token for creating events and rotating operator tokens.
    admin_token: str
    credential_ttl_seconds: int = 24 * 3600
    max_csv_bytes: int = 2_000_000
    max_csv_rows: int = 5_000
    max_receipts_per_request: int = 500
    retry_base_seconds: float = 30.0
    retry_max_seconds: float = 3_600.0
    max_delivery_attempts: int = 8
    send_lease_seconds: float = 300.0
    cloud_export_url: str | None = None
    cloud_export_token: str | None = None

    def __post_init__(self) -> None:
        if len(self.master_secret) < 32:
            raise ConfigError("master_secret must be at least 32 bytes")
        if len(self.admin_token) < 24:
            raise ConfigError("admin_token must be at least 24 characters")
        if self.cloud_export_url:
            url = urlsplit(self.cloud_export_url)
            if (not url.hostname or url.username is not None or url.password is not None
                    or url.query or url.fragment or "{" in url.netloc or "}" in url.netloc):
                raise ConfigError("cloud_export_url requires a fixed host without credentials")
            local = url.scheme == "http" and url.hostname in {"127.0.0.1", "localhost", "::1"}
            if not (url.scheme == "https" or local):
                raise ConfigError("cloud_export_url must use https (http only for localhost)")

    @classmethod
    def from_env(cls) -> "Settings":
        """Read EDITH_VENUE_* variables. Fails closed when a secret is missing."""

        def need(name: str) -> str:
            value = os.environ.get(name, "").strip()
            if not value:
                raise ConfigError(f"{name} is required")
            return value

        try:
            secret = bytes.fromhex(need("EDITH_VENUE_SECRET"))
        except ValueError as exc:
            raise ConfigError("EDITH_VENUE_SECRET must be hex") from exc
        return cls(
            database_path=os.environ.get("EDITH_VENUE_DB", "venue.sqlite3"),
            master_secret=secret,
            admin_token=need("EDITH_VENUE_ADMIN_TOKEN"),
            cloud_export_url=os.environ.get("EDITH_VENUE_CLOUD_URL") or None,
            cloud_export_token=os.environ.get("EDITH_VENUE_CLOUD_TOKEN") or None,
        )
