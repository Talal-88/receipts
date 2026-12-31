from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

APP_ROLE = "receipts_app"  # the database login the API uses, created by a migration


class Settings(BaseSettings):
    """Read from RECEIPTS_* environment variables, or from a local .env file."""

    model_config = SettingsConfigDict(env_prefix="RECEIPTS_", env_file=".env", extra="ignore")

    host: str = "127.0.0.1"
    port: int = 8000
    log_level: Literal["debug", "info", "warning", "error"] = "info"

    db_host: str = "127.0.0.1"
    db_port: int = 5433
    db_name: str = "receipts"
    db_user: str = "receipts"  # owns the tables
    db_password: SecretStr = SecretStr("")
    db_app_password: SecretStr = SecretStr("")

    @property
    def database_url(self) -> URL:
        """For the API: a login that cannot edit the change log."""
        return self._url(APP_ROLE, self.db_app_password)

    @property
    def owner_database_url(self) -> URL:
        """For migrations and the sample data, which need full rights."""
        return self._url(self.db_user, self.db_password)

    def _url(self, user: str, password: SecretStr) -> URL:
        return URL.create(
            "postgresql+psycopg",
            username=user,
            password=password.get_secret_value() or None,
            host=self.db_host,
            port=self.db_port,
            database=self.db_name,
        )
