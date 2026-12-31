import pytest
from pydantic import ValidationError

from receipts.config import Settings


def test_settings_are_read_from_the_environment(monkeypatch):
    monkeypatch.setenv("RECEIPTS_PORT", "9000")

    assert Settings(_env_file=None).port == 9000


def test_api_is_only_reachable_from_this_machine_by_default(monkeypatch):
    monkeypatch.delenv("RECEIPTS_HOST", raising=False)

    assert Settings(_env_file=None).host == "127.0.0.1"


def test_database_passwords_are_passed_through_but_never_shown(monkeypatch):
    monkeypatch.setenv("RECEIPTS_DB_PASSWORD", "p@ss/word")
    monkeypatch.setenv("RECEIPTS_DB_APP_PASSWORD", "app/s3cret")

    settings = Settings(_env_file=None)

    assert settings.owner_database_url.password == "p@ss/word"
    assert settings.database_url.password == "app/s3cret"
    shown = f"{settings!r} {settings.owner_database_url} {settings.database_url}"
    assert "p@ss/word" not in shown
    assert "app/s3cret" not in shown


def test_the_api_does_not_log_in_as_the_owner_of_the_tables():
    settings = Settings(_env_file=None)

    assert settings.database_url.username == "receipts_app"
    assert settings.owner_database_url.username != "receipts_app"


def test_unknown_log_level_is_rejected(monkeypatch):
    monkeypatch.setenv("RECEIPTS_LOG_LEVEL", "loud")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)
