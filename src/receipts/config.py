from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

# Database logins with few rights, created by migrations.
APP_ROLE = "receipts_app"  # the API, and whoever does the work
VERIFIER_ROLE = "receipts_verifier"  # opens tasks, checks them and issues receipts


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
    db_verifier_password: SecretStr = SecretStr("")

    claude_model: str = "claude-haiku-5-5"
    # Under the name that Anthropic's own tools use. Left out, their saved sign-in is used.
    anthropic_api_key: SecretStr = Field(SecretStr(""), validation_alias="ANTHROPIC_API_KEY")

    @property
    def database_url(self) -> URL:
        """For the API and the work: a login that cannot edit the change log or close a task."""
        return self._url(APP_ROLE, self.db_app_password)

    @property
    def verifier_database_url(self) -> URL:
        """For running and checking tasks: a login that cannot change the shop."""
        return self._url(VERIFIER_ROLE, self.db_verifier_password)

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
