from typing import Any
from urllib.parse import urlparse

from src.crawler.credential_profiles import domain_matches, normalize_domain
from src.crawler.session_vault import storage_state_cookies_for_http


def _target_domain(url: str) -> str:
    return normalize_domain(urlparse(url).hostname)


def request_credentials_allowed(config, url: str) -> bool:
    allowed_domains = config.get(
        "crawler.request_credential_allowed_domains",
        None,
    )
    if allowed_domains is None:
        return True
    if not isinstance(allowed_domains, list):
        return False
    target_domain = _target_domain(url)
    return any(
        domain_matches(target_domain, allowed_domain)
        for allowed_domain in allowed_domains
    )


def request_session_allowed(config, url: str) -> bool:
    allowed_domains = config.get(
        "crawler.request_session_allowed_domains",
        None,
    )
    if not isinstance(allowed_domains, list):
        return False
    target_domain = _target_domain(url)
    return any(
        domain_matches(target_domain, allowed_domain)
        for allowed_domain in allowed_domains
    )


def playwright_storage_state(config, target_url: str) -> dict[str, Any] | None:
    if not request_session_allowed(config, target_url):
        return None
    storage_state = config.get("crawler.request_storage_state")
    if not isinstance(storage_state, dict):
        return None
    return storage_state


def scoped_request_headers(config, url: str) -> dict[str, str]:
    if not request_credentials_allowed(config, url):
        return {}
    raw_headers = config.get("crawler.request_headers", {}) or {}
    if not isinstance(raw_headers, dict):
        return {}
    return {
        str(name): str(value)
        for name, value in raw_headers.items()
        if name and value is not None
    }


def _request_cookies(config):
    missing = object()
    request_cookies = config.get("crawler.request_cookies", missing)
    if request_cookies is missing:
        return None
    return request_cookies


def _global_cookies_for_url(config, url: str):
    target_domain = _target_domain(url)
    global_cookies = config.get("crawler.cookies", {}) or {}
    if not isinstance(global_cookies, dict):
        return []
    for configured_domain, cookies in global_cookies.items():
        if domain_matches(target_domain, configured_domain):
            return cookies if isinstance(cookies, list) else []
    return []


def _normalize_cookie_objects(
    raw_cookies,
    default_domain: str,
    include_domain,
) -> list[dict[str, Any]]:
    if isinstance(raw_cookies, dict):
        raw_cookies = [
            {"name": name, "value": value}
            for name, value in raw_cookies.items()
        ]
    if not isinstance(raw_cookies, list):
        return []

    cookies = []
    for raw_cookie in raw_cookies:
        if not isinstance(raw_cookie, dict):
            continue
        name = str(raw_cookie.get("name") or "").strip()
        if not name or "value" not in raw_cookie:
            continue
        cookie_domain = normalize_domain(raw_cookie.get("domain"))
        resolved_domain = cookie_domain or default_domain
        if not include_domain(resolved_domain):
            continue
        cookie = {
            "name": name,
            "value": str(raw_cookie.get("value") or ""),
            "domain": resolved_domain,
            "path": str(raw_cookie.get("path") or "/"),
        }
        for key in ("secure", "httpOnly", "sameSite", "expires"):
            if raw_cookie.get(key) is not None:
                cookie[key] = raw_cookie[key]
        cookies.append(cookie)
    return cookies


def scoped_cookie_objects(config, url: str) -> list[dict[str, Any]]:
    target_domain = _target_domain(url)
    storage_state = playwright_storage_state(config, url)
    session_cookies = (
        storage_state_cookies_for_http(storage_state, url)
        if storage_state
        else []
    )

    if not request_credentials_allowed(config, url):
        return session_cookies

    raw_cookies = _request_cookies(config)
    if raw_cookies is None:
        raw_cookies = (
            []
            if storage_state is not None
            else _global_cookies_for_url(config, url)
        )
    credential_cookies = _normalize_cookie_objects(
        raw_cookies,
        target_domain,
        lambda cookie_domain: domain_matches(target_domain, cookie_domain),
    )
    merged = {}
    for cookie in session_cookies + credential_cookies:
        merged[(cookie["name"], cookie.get("domain"), cookie.get("path", "/"))] = cookie
    return list(merged.values())


def playwright_cookie_objects(config, target_url: str) -> list[dict[str, Any]]:
    if not request_credentials_allowed(config, target_url):
        return []

    target_domain = _target_domain(target_url)
    request_cookies = _request_cookies(config)
    if request_cookies is None:
        return scoped_cookie_objects(config, target_url)

    allowed_domains = config.get(
        "crawler.request_credential_allowed_domains",
        None,
    )
    if allowed_domains is None:
        include_domain = lambda _cookie_domain: True
    else:
        include_domain = lambda cookie_domain: any(
            domain_matches(cookie_domain, allowed_domain)
            for allowed_domain in allowed_domains
        )
    return _normalize_cookie_objects(
        request_cookies,
        target_domain,
        include_domain,
    )


def apply_request_credentials(config, url: str, headers: dict) -> None:
    headers.update(scoped_request_headers(config, url))
    cookies = scoped_cookie_objects(config, url)
    if cookies:
        headers["Cookie"] = "; ".join(
            f"{cookie['name']}={cookie['value']}"
            for cookie in cookies
        )
