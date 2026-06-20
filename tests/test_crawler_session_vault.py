import base64

import pytest

from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.db.models import CrawlerSessionProfileModel
from src.crawler.session_vault import (
    CrawlerSessionVault,
    CrawlerSessionVaultError,
    SessionProfileDisabledError,
    SessionProfileScopeError,
    storage_state_cookies_for_http,
)


@pytest.fixture
def session_db(tmp_path):
    config = ConfigManager()
    config.set("database.db_type", "sqlite")
    config.set("database.sqlite_path", str(tmp_path / "session_vault.db"))
    config.set("database.journal_mode", "OFF")
    config.set("crawler.session_vault.key_env", "TEST_CRAWLER_SESSION_KEY")
    config.set("crawler.session_vault.max_state_bytes", 1024 * 1024)
    db = DBManager(config)
    yield config, db
    db.Session.remove()
    db.engine.dispose()


def _fernet_key() -> str:
    return base64.urlsafe_b64encode(b"qa-session-vault-key-material!!!").decode()


def _storage_state() -> dict:
    return {
        "cookies": [
            {
                "name": "session",
                "value": "top-secret-cookie",
                "domain": ".example.com",
                "path": "/",
                "secure": True,
                "httpOnly": True,
                "sameSite": "Lax",
            },
            {
                "name": "cdn_auth",
                "value": "top-secret-cdn-cookie",
                "domain": "cdn.example.com",
                "path": "/",
            },
        ],
        "origins": [
            {
                "origin": "https://example.com",
                "localStorage": [
                    {"name": "access_token", "value": "top-secret-local-storage"}
                ],
            }
        ],
    }


def test_session_vault_encrypts_state_and_returns_safe_metadata(
    session_db,
    monkeypatch,
):
    config, db = session_db
    monkeypatch.setenv("TEST_CRAWLER_SESSION_KEY", _fernet_key())
    vault = CrawlerSessionVault(config, db)

    metadata = vault.save_imported_profile(
        profile_id="member_gallery",
        label="会员图库",
        allowed_domains=["example.com"],
        storage_state=_storage_state(),
    )

    assert metadata["id"] == "member_gallery"
    assert metadata["label"] == "会员图库"
    assert metadata["allowed_domains"] == ["example.com"]
    assert metadata["enabled"] is True
    assert metadata["source"] == "import"
    assert "cookies" not in metadata
    assert "origins" not in metadata
    assert "key_env" not in metadata
    assert vault.list_profiles() == [metadata]

    session = db.Session()
    try:
        row = session.get(CrawlerSessionProfileModel, "member_gallery")
        assert row is not None
        persisted_bytes = bytes(row.encrypted_state)
        assert row.allowed_domains == '["example.com"]'
    finally:
        db.Session.remove()
    assert b"top-secret-cookie" not in persisted_bytes
    assert b"top-secret-cdn-cookie" not in persisted_bytes
    assert b"top-secret-local-storage" not in persisted_bytes

    loaded = vault.load_for_target(
        "member_gallery",
        "https://images.example.com/private/gallery",
    )
    assert loaded == _storage_state()


def test_session_vault_rejects_storage_outside_declared_domain_scope(
    session_db,
    monkeypatch,
):
    config, db = session_db
    monkeypatch.setenv("TEST_CRAWLER_SESSION_KEY", _fernet_key())
    vault = CrawlerSessionVault(config, db)
    state = _storage_state()
    state["cookies"].append(
        {
            "name": "unrelated",
            "value": "must-not-be-imported",
            "domain": ".other.example.net",
            "path": "/",
        }
    )

    with pytest.raises(SessionProfileScopeError, match="other.example.net"):
        vault.save_imported_profile(
            profile_id="member_gallery",
            label="会员图库",
            allowed_domains=["example.com"],
            storage_state=state,
        )

    assert db.get_crawler_session_profile("member_gallery") == {}


def test_session_vault_blocks_disabled_and_unapproved_targets(
    session_db,
    monkeypatch,
):
    config, db = session_db
    monkeypatch.setenv("TEST_CRAWLER_SESSION_KEY", _fernet_key())
    vault = CrawlerSessionVault(config, db)
    vault.save_imported_profile(
        profile_id="member_gallery",
        label="会员图库",
        allowed_domains=["example.com"],
        storage_state=_storage_state(),
    )

    with pytest.raises(SessionProfileScopeError, match="unapproved.example.net"):
        vault.load_for_target(
            "member_gallery",
            "https://unapproved.example.net/gallery",
        )

    disabled = vault.set_enabled("member_gallery", False)
    assert disabled["enabled"] is False
    with pytest.raises(SessionProfileDisabledError):
        vault.load_for_target(
            "member_gallery",
            "https://example.com/gallery",
        )


def test_session_vault_requires_environment_key(session_db, monkeypatch):
    config, db = session_db
    monkeypatch.delenv("TEST_CRAWLER_SESSION_KEY", raising=False)
    vault = CrawlerSessionVault(config, db)

    with pytest.raises(CrawlerSessionVaultError, match="TEST_CRAWLER_SESSION_KEY"):
        vault.save_imported_profile(
            profile_id="member_gallery",
            label="会员图库",
            allowed_domains=["example.com"],
            storage_state=_storage_state(),
        )


def test_storage_state_http_cookies_are_target_scoped():
    state = _storage_state()

    example_cookies = storage_state_cookies_for_http(
        state,
        "https://images.example.com/protected.jpg",
    )
    assert {cookie["name"] for cookie in example_cookies} == {
        "session",
    }

    cdn_cookies = storage_state_cookies_for_http(
        state,
        "https://cdn.example.com/protected.mp4",
    )
    assert {cookie["name"] for cookie in cdn_cookies} == {
        "session",
        "cdn_auth",
    }

    assert storage_state_cookies_for_http(
        state,
        "https://other.example.net/file.jpg",
    ) == []
