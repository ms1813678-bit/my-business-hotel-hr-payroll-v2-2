import pytest
from pydantic import ValidationError
from app.config import Settings

SECRET = "test-session-secret-with-more-than-32-characters"


def build(**overrides):
    values = {"database_url": "postgresql+psycopg://test_user:test_password@localhost:5432/test_db", "session_secret": SECRET}
    values.update(overrides)
    return Settings(_env_file=None, **values)


@pytest.mark.parametrize("url", ["", "postgresql+psycopg://hr:CHANGE_ME@localhost/db", "sqlite:///./test.db"])
def test_database_url_rejects_placeholder_empty_or_non_postgres(url):
    with pytest.raises(ValidationError):
        build(database_url=url)


def test_database_url_accepts_explicit_postgres():
    assert build().database_url.startswith("postgresql+psycopg://")


@pytest.mark.parametrize("secret", ["", "short", "CHANGE_THIS_TO_A_LONG_RANDOM_SECRET"])
def test_session_secret_rejects_missing_short_or_placeholder(secret):
    with pytest.raises(ValidationError):
        build(session_secret=secret)

@pytest.mark.parametrize(
    "host",
    ["192.168.1.20", "10.0.0.5", "db.hotel.local", "example.com"],
)
def test_database_url_rejects_remote_postgres_hosts(host):
    with pytest.raises(ValidationError, match="on this computer only"):
        build(database_url=f"postgresql+psycopg://test_user:test_password@{host}:5432/test_db")


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "[::1]"])
def test_database_url_accepts_loopback_postgres_hosts(host):
    assert build(
        database_url=f"postgresql+psycopg://test_user:test_password@{host}:5432/test_db"
    ).database_url.startswith("postgresql+psycopg://")


def test_a_bad_database_url_refuses_in_three_languages_without_a_traceback(monkeypatch, capsys):
    """Mo's rule: every text a user can see exists in Arabic, English and Chinese. This one is printed at start-up."""
    from app import config

    monkeypatch.setenv("DATABASE_URL", "sqlite:///synthetic.db")
    monkeypatch.setenv("SESSION_SECRET", "local-test-only-session-secret-0123456789abcdef")
    with pytest.raises(SystemExit) as exit_info:
        config._load_settings()
    assert exit_info.value.code == 2
    printed = capsys.readouterr().err
    assert "لا يمكن تشغيل البرنامج" in printed
    assert "The program cannot start" in printed
    assert "程序无法启动" in printed
    assert "PostgreSQL" in printed and "SQLite" in printed
