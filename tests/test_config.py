import pytest
from pydantic import ValidationError

from receipts.__main__ import main
from receipts.config import Settings


def test_settings_are_read_from_the_environment(monkeypatch):
    monkeypatch.setenv("RECEIPTS_PORT", "9000")

    assert Settings(_env_file=None).port == 9000


def test_the_api_cannot_be_opened_to_other_computers(monkeypatch):
    given = {}
    monkeypatch.setattr("uvicorn.run", lambda *_, **options: given.update(options))
    for name in ("RECEIPTS_HOST", "UVICORN_HOST", "HOST"):
        monkeypatch.setenv(name, "0.0.0.0")

    main()

    assert given["host"] == "127.0.0.1"


def test_database_passwords_are_passed_through_but_never_shown(monkeypatch):
    monkeypatch.setenv("RECEIPTS_DB_PASSWORD", "p@ss/word")
    monkeypatch.setenv("RECEIPTS_DB_APP_PASSWORD", "app/s3cret")
    monkeypatch.setenv("RECEIPTS_DB_VERIFIER_PASSWORD", "ver1fier:")

    settings = Settings(_env_file=None)

    assert settings.owner_database_url.password == "p@ss/word"
    assert settings.database_url.password == "app/s3cret"
    assert settings.verifier_database_url.password == "ver1fier:"
    shown = (
        f"{settings!r} {settings.owner_database_url} {settings.database_url} "
        f"{settings.verifier_database_url}"
    )
    for password in ["p@ss/word", "app/s3cret", "ver1fier:"]:
        assert password not in shown


def test_owner_worker_and_verifier_each_have_their_own_login():
    settings = Settings(_env_file=None)

    assert settings.owner_database_url.username == "receipts"
    assert settings.database_url.username == "receipts_app"
    assert settings.verifier_database_url.username == "receipts_verifier"


def test_unknown_log_level_is_rejected(monkeypatch):
    monkeypatch.setenv("RECEIPTS_LOG_LEVEL", "loud")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)
