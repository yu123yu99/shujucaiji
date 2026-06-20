import base64
import time

from src.config.config_manager import ConfigManager
from src.crawler.interactive_session import (
    CrawlerSessionVerifier,
    InteractiveSessionManager,
)
from src.crawler.session_vault import CrawlerSessionVault
from src.db.db_manager import DBManager


def _fernet_key() -> str:
    return base64.urlsafe_b64encode(
        b"qa-interactive-session-key-data!"
    ).decode()


def _wait_for_status(manager, operation_id, expected, timeout=2.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        status = manager.get_status(operation_id)
        if status["status"] == expected:
            return status
        time.sleep(0.01)
    raise AssertionError(
        f"Operation {operation_id} did not reach {expected}: "
        f"{manager.get_status(operation_id)}"
    )


def test_interactive_session_manager_captures_and_encrypts_browser_state(
    tmp_path,
    monkeypatch,
):
    config = ConfigManager()
    config.set("database.db_type", "sqlite")
    config.set("database.sqlite_path", str(tmp_path / "interactive_sessions.db"))
    config.set("database.journal_mode", "OFF")
    config.set("crawler.session_vault.key_env", "TEST_INTERACTIVE_SESSION_KEY")
    config.set("crawler.session_vault.max_state_bytes", 1024 * 1024)
    config.set("crawler.session_login.timeout_seconds", 2)
    monkeypatch.setenv("TEST_INTERACTIVE_SESSION_KEY", _fernet_key())
    db = DBManager(config)
    state = {
        "cookies": [
            {
                "name": "session",
                "value": "interactive-secret",
                "domain": "example.com",
                "path": "/",
            }
        ],
        "origins": [],
    }
    calls = {}

    class FakePage:
        def goto(self, url, **kwargs):
            calls["goto"] = (url, kwargs)

    class FakeContext:
        def new_page(self):
            return FakePage()

        def storage_state(self):
            return state

        def close(self):
            calls["context_closed"] = True

    class FakeBrowser:
        def new_context(self):
            return FakeContext()

        def close(self):
            calls["browser_closed"] = True

    class FakeChromium:
        def launch(self, **kwargs):
            calls["launch"] = kwargs
            return FakeBrowser()

    class FakePlaywright:
        chromium = FakeChromium()

    class FakePlaywrightContextManager:
        def __enter__(self):
            return FakePlaywright()

        def __exit__(self, exc_type, exc, traceback):
            return False

    manager = InteractiveSessionManager(
        playwright_factory=lambda: FakePlaywrightContextManager()
    )
    operation = manager.start(
        config=config,
        db=db,
        profile_id="member_gallery",
        label="会员图库",
        allowed_domains=["example.com"],
        login_url="https://example.com/login",
    )

    _wait_for_status(manager, operation["operation_id"], "waiting_for_login")
    manager.capture(operation["operation_id"])
    completed = _wait_for_status(
        manager,
        operation["operation_id"],
        "completed",
    )

    assert completed["profile_id"] == "member_gallery"
    assert completed["allowed_domains"] == ["example.com"]
    assert calls["launch"]["headless"] is False
    assert calls["goto"][0] == "https://example.com/login"
    assert calls["context_closed"] is True
    assert calls["browser_closed"] is True
    loaded = CrawlerSessionVault(config, db).load_for_target(
        "member_gallery",
        "https://example.com/gallery",
    )
    assert loaded == state

    db.Session.remove()
    db.engine.dispose()


def test_session_verifier_uses_encrypted_state_and_updates_metadata(
    tmp_path,
    monkeypatch,
):
    config = ConfigManager()
    config.set("database.db_type", "sqlite")
    config.set("database.sqlite_path", str(tmp_path / "verified_sessions.db"))
    config.set("database.journal_mode", "OFF")
    config.set("crawler.session_vault.key_env", "TEST_INTERACTIVE_SESSION_KEY")
    config.set("crawler.session_vault.max_state_bytes", 1024 * 1024)
    config.set("crawler.session_login.navigation_timeout_ms", 5000)
    monkeypatch.setenv("TEST_INTERACTIVE_SESSION_KEY", _fernet_key())
    db = DBManager(config)
    state = {
        "cookies": [
            {
                "name": "session",
                "value": "verify-secret",
                "domain": "example.com",
                "path": "/",
            }
        ],
        "origins": [],
    }
    CrawlerSessionVault(config, db).save_imported_profile(
        profile_id="member_gallery",
        label="会员图库",
        allowed_domains=["example.com"],
        storage_state=state,
    )
    calls = {}

    class FakeResponse:
        status = 200

    class FakePage:
        url = "https://example.com/account"

        def goto(self, url, **kwargs):
            calls["goto"] = (url, kwargs)
            return FakeResponse()

    class FakeContext:
        def new_page(self):
            return FakePage()

        def close(self):
            return None

    class FakeBrowser:
        def new_context(self, **kwargs):
            calls["context_options"] = kwargs
            return FakeContext()

        def close(self):
            return None

    class FakeChromium:
        def launch(self, **kwargs):
            calls["launch"] = kwargs
            return FakeBrowser()

    class FakePlaywright:
        chromium = FakeChromium()

    class FakePlaywrightContextManager:
        def __enter__(self):
            return FakePlaywright()

        def __exit__(self, exc_type, exc, traceback):
            return False

    verifier = CrawlerSessionVerifier(
        playwright_factory=lambda: FakePlaywrightContextManager()
    )
    result = verifier.verify(
        config=config,
        db=db,
        profile_id="member_gallery",
        target_url="https://example.com/account",
    )

    assert result["valid"] is True
    assert result["http_status"] == 200
    assert result["final_url"] == "https://example.com/account"
    assert calls["context_options"]["storage_state"] == state
    metadata = CrawlerSessionVault(config, db).get_public_profile(
        "member_gallery"
    )
    assert metadata["last_verification_status"] == "valid"
    assert metadata["last_verified_at"] is not None

    db.Session.remove()
    db.engine.dispose()
