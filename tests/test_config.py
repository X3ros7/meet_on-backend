import pytest

from app.config import Settings

BASE = {
    "DATABASE_URL": "sqlite+aiosqlite://",
    "REDIS_URL": "redis://localhost:6379/0",
    "SECRET_KEY": "test-secret-key-test-secret-key-0123456789",
}


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    monkeypatch.delenv("CORS_ORIGINS", raising=False)
    for key, value in BASE.items():
        monkeypatch.setenv(key, value)


def test_cors_origins_default():
    assert Settings(_env_file=None).cors_origins == ["*"]


def test_cors_origins_wildcard_from_env(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "*")
    assert Settings(_env_file=None).cors_origins == ["*"]


def test_cors_origins_comma_separated(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "http://localhost:3000, https://app.example.com")
    assert Settings(_env_file=None).cors_origins == [
        "http://localhost:3000",
        "https://app.example.com",
    ]


def test_cors_origins_json_list(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", '["https://a.example.com"]')
    assert Settings(_env_file=None).cors_origins == ["https://a.example.com"]


def test_short_secret_key_is_rejected(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "short")
    with pytest.raises(ValueError):
        Settings(_env_file=None)
