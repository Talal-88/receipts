import pytest
from pydantic import ValidationError

from receipts.config import Settings


def test_settings_are_read_from_the_environment(monkeypatch):
    monkeypatch.setenv("RECEIPTS_PORT", "9000")

    assert Settings(_env_file=None).port == 9000


def test_api_is_only_reachable_from_this_machine_by_default(monkeypatch):
    monkeypatch.delenv("RECEIPTS_HOST", raising=False)

    assert Settings(_env_file=None).host == "127.0.0.1"


def test_database_password_is_passed_through_but_never_shown(monkeypatch):
    monkeypatch.setenv("RECEIPTS_DB_PASSWORD", "p@ss/word")

    settings = Settings(_env_file=None)

    assert settings.database_url.password == "p@ss/word"
    assert "p@ss/word" not in repr(settings)
    assert "p@ss/word" not in str(settings.database_url)


def test_unknown_log_level_is_rejected(monkeypatch):
    monkeypatch.setenv("RECEIPTS_LOG_LEVEL", "loud")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)
