import threading
import time
import uuid
from typing import Any, Callable
from urllib.parse import urlparse

from src.crawler.credential_profiles import domain_matches, normalize_domain
from src.crawler.session_vault import (
    CrawlerSessionVault,
    SessionProfileScopeError,
)


TERMINAL_STATUSES = {"completed", "failed", "cancelled", "timed_out"}


class InteractiveSessionOperationError(ValueError):
    pass


class InteractiveSessionManager:
    def __init__(self, playwright_factory: Callable | None = None):
        self._playwright_factory = playwright_factory
        self._operations: dict[str, dict[str, Any]] = {}
        self._lock = threading.RLock()

    @staticmethod
    def _public_operation(operation: dict[str, Any]) -> dict[str, Any]:
        return {
            "operation_id": operation["operation_id"],
            "profile_id": operation["profile_id"],
            "label": operation["label"],
            "allowed_domains": list(operation["allowed_domains"]),
            "login_url": operation["login_url"],
            "status": operation["status"],
            "message": operation["message"],
        }

    @staticmethod
    def _normalize_allowed_domains(raw_domains: list[str]) -> list[str]:
        if not isinstance(raw_domains, list):
            raise SessionProfileScopeError("allowed_domains must be a list.")
        domains = []
        for raw_domain in raw_domains:
            domain = normalize_domain(raw_domain)
            if not domain:
                raise SessionProfileScopeError(
                    "allowed_domains contains an empty domain."
                )
            if domain not in domains:
                domains.append(domain)
        if not domains:
            raise SessionProfileScopeError(
                "At least one allowed domain is required."
            )
        return domains

    def start(
        self,
        *,
        config,
        db,
        profile_id: str,
        label: str,
        allowed_domains: list[str],
        login_url: str,
    ) -> dict[str, Any]:
        domains = self._normalize_allowed_domains(allowed_domains)
        parsed_login_url = urlparse(login_url)
        login_domain = normalize_domain(parsed_login_url.hostname)
        if (
            parsed_login_url.scheme not in {"http", "https"}
            or not login_domain
            or not any(
                domain_matches(login_domain, allowed_domain)
                for allowed_domain in domains
            )
        ):
            raise SessionProfileScopeError(
                f"Login URL domain {login_domain or '<empty>'} is outside the session scope."
            )

        operation_id = uuid.uuid4().hex
        operation = {
            "operation_id": operation_id,
            "profile_id": str(profile_id or "").strip(),
            "label": str(label or profile_id).strip(),
            "allowed_domains": domains,
            "login_url": login_url,
            "status": "starting",
            "message": "正在启动登录浏览器。",
            "capture_event": threading.Event(),
            "cancel_event": threading.Event(),
        }
        with self._lock:
            self._operations[operation_id] = operation

        thread = threading.Thread(
            target=self._run_operation,
            args=(config, db, operation_id),
            daemon=True,
            name=f"CrawlerSessionLogin-{operation_id[:8]}",
        )
        thread.start()
        return self._public_operation(operation)

    def get_status(self, operation_id: str) -> dict[str, Any]:
        with self._lock:
            operation = self._operations.get(operation_id)
            if operation is None:
                raise InteractiveSessionOperationError(
                    f"Unknown interactive session operation: {operation_id}"
                )
            return self._public_operation(operation)

    def capture(self, operation_id: str) -> dict[str, Any]:
        with self._lock:
            operation = self._operations.get(operation_id)
            if operation is None:
                raise InteractiveSessionOperationError(
                    f"Unknown interactive session operation: {operation_id}"
                )
            if operation["status"] != "waiting_for_login":
                raise InteractiveSessionOperationError(
                    "The login browser is not ready to capture a session."
                )
            operation["status"] = "capturing"
            operation["message"] = "正在读取浏览器会话并加密保存。"
            operation["capture_event"].set()
            return self._public_operation(operation)

    def cancel(self, operation_id: str) -> dict[str, Any]:
        with self._lock:
            operation = self._operations.get(operation_id)
            if operation is None:
                raise InteractiveSessionOperationError(
                    f"Unknown interactive session operation: {operation_id}"
                )
            if operation["status"] in TERMINAL_STATUSES:
                return self._public_operation(operation)
            operation["cancel_event"].set()
            operation["message"] = "正在取消登录会话。"
            return self._public_operation(operation)

    def _set_status(
        self,
        operation_id: str,
        status: str,
        message: str,
    ) -> None:
        with self._lock:
            operation = self._operations.get(operation_id)
            if operation is not None:
                operation["status"] = status
                operation["message"] = message

    def _get_playwright_factory(self):
        if self._playwright_factory is not None:
            return self._playwright_factory
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise InteractiveSessionOperationError(
                "Playwright is not installed in this Python environment."
            ) from exc
        return sync_playwright

    def _run_operation(self, config, db, operation_id: str) -> None:
        with self._lock:
            operation = self._operations[operation_id]
        timeout_seconds = float(
            config.get("crawler.session_login.timeout_seconds", 300)
        )
        navigation_timeout_ms = int(
            config.get("crawler.session_login.navigation_timeout_ms", 30000)
        )
        wait_until = str(
            config.get("crawler.session_login.wait_until", "domcontentloaded")
        )
        browser = None
        context = None
        try:
            with self._get_playwright_factory()() as playwright:
                browser = playwright.chromium.launch(
                    headless=False,
                    args=["--disable-dev-shm-usage"],
                )
                context = browser.new_context()
                page = context.new_page()
                page.goto(
                    operation["login_url"],
                    wait_until=wait_until,
                    timeout=navigation_timeout_ms,
                )
                self._set_status(
                    operation_id,
                    "waiting_for_login",
                    "请在浏览器中完成登录，然后返回平台保存会话。",
                )
                deadline = time.monotonic() + timeout_seconds
                while time.monotonic() < deadline:
                    if operation["cancel_event"].is_set():
                        self._set_status(
                            operation_id,
                            "cancelled",
                            "登录会话已取消。",
                        )
                        return
                    if operation["capture_event"].wait(timeout=0.05):
                        storage_state = context.storage_state()
                        CrawlerSessionVault(config, db).save_imported_profile(
                            profile_id=operation["profile_id"],
                            label=operation["label"],
                            allowed_domains=operation["allowed_domains"],
                            storage_state=storage_state,
                            source="interactive",
                        )
                        self._set_status(
                            operation_id,
                            "completed",
                            "登录会话已加密保存。",
                        )
                        return
                self._set_status(
                    operation_id,
                    "timed_out",
                    "登录会话已超时，请重新开始。",
                )
        except Exception as exc:
            self._set_status(
                operation_id,
                "failed",
                f"登录会话失败：{exc}",
            )
        finally:
            if context is not None:
                try:
                    context.close()
                except Exception:
                    pass
            if browser is not None:
                try:
                    browser.close()
                except Exception:
                    pass


class CrawlerSessionVerifier:
    def __init__(self, playwright_factory: Callable | None = None):
        self._playwright_factory = playwright_factory

    def _get_playwright_factory(self):
        if self._playwright_factory is not None:
            return self._playwright_factory
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise InteractiveSessionOperationError(
                "Playwright is not installed in this Python environment."
            ) from exc
        return sync_playwright

    def verify(
        self,
        *,
        config,
        db,
        profile_id: str,
        target_url: str,
    ) -> dict[str, Any]:
        storage_state = CrawlerSessionVault(config, db).load_for_target(
            profile_id,
            target_url,
        )
        navigation_timeout_ms = int(
            config.get("crawler.session_login.navigation_timeout_ms", 30000)
        )
        wait_until = str(
            config.get("crawler.session_login.wait_until", "domcontentloaded")
        )
        browser = None
        context = None
        try:
            with self._get_playwright_factory()() as playwright:
                browser = playwright.chromium.launch(
                    headless=True,
                    args=["--disable-dev-shm-usage"],
                )
                context = browser.new_context(storage_state=storage_state)
                page = context.new_page()
                response = page.goto(
                    target_url,
                    wait_until=wait_until,
                    timeout=navigation_timeout_ms,
                )
                http_status = getattr(response, "status", None)
                valid = http_status is None or 200 <= int(http_status) < 400
                status = "valid" if valid else "invalid"
                db.set_crawler_session_profile_verification(
                    profile_id,
                    status,
                )
                return {
                    "valid": valid,
                    "http_status": http_status,
                    "final_url": page.url,
                }
        except Exception:
            db.set_crawler_session_profile_verification(
                profile_id,
                "error",
            )
            raise
        finally:
            if context is not None:
                try:
                    context.close()
                except Exception:
                    pass
            if browser is not None:
                try:
                    browser.close()
                except Exception:
                    pass
