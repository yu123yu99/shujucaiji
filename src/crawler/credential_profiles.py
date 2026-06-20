import json
import os
import re
from typing import Any
from urllib.parse import urlparse


class CrawlerCredentialProfileError(ValueError):
    pass


_ENV_NAME_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_FORBIDDEN_HEADER_NAMES = {
    "connection",
    "content-length",
    "cookie",
    "host",
    "proxy-authorization",
    "proxy-connection",
    "set-cookie",
    "transfer-encoding",
}


def normalize_domain(value: Any) -> str:
    return str(value or "").strip().lower().lstrip(".").rstrip(".")


def domain_matches(hostname: str, allowed_domain: str) -> bool:
    host = normalize_domain(hostname)
    domain = normalize_domain(allowed_domain)
    return bool(host and domain and (host == domain or host.endswith(f".{domain}")))


def _configured_profiles(config) -> list[dict[str, Any]]:
    profiles = config.get("crawler.credential_profiles", []) or []
    if not isinstance(profiles, list):
        raise CrawlerCredentialProfileError(
            "crawler.credential_profiles must be a list."
        )
    return [profile for profile in profiles if isinstance(profile, dict)]


def _profile_env_names(profile: dict[str, Any]) -> list[str]:
    names = []
    for key in ("cookies_env", "headers_env"):
        env_name = str(profile.get(key) or "").strip()
        if env_name:
            names.append(env_name)
    return names


def _profile_is_configured(profile: dict[str, Any]) -> bool:
    env_names = _profile_env_names(profile)
    return bool(env_names) and all(bool(os.getenv(env_name)) for env_name in env_names)


def list_public_crawler_credential_profiles(config) -> list[dict[str, Any]]:
    public_profiles = []
    for profile in _configured_profiles(config):
        profile_id = str(profile.get("id") or "").strip()
        if not profile_id:
            continue
        allowed_domains = [
            domain
            for domain in (
                normalize_domain(value)
                for value in (profile.get("allowed_domains") or [])
            )
            if domain
        ]
        public_profiles.append({
            "id": profile_id,
            "label": str(profile.get("label") or profile_id),
            "description": str(profile.get("description") or ""),
            "allowed_domains": allowed_domains,
            "configured": _profile_is_configured(profile),
        })
    return public_profiles


def _read_json_environment(profile: dict[str, Any], field_name: str):
    env_name = str(profile.get(field_name) or "").strip()
    if not env_name:
        return None
    if not _ENV_NAME_PATTERN.fullmatch(env_name):
        raise CrawlerCredentialProfileError(
            f"Invalid environment variable name for {field_name}."
        )
    raw_value = os.getenv(env_name)
    if not raw_value:
        raise CrawlerCredentialProfileError(
            f"Crawler credential profile is not configured: {profile.get('id')}."
        )
    try:
        return json.loads(raw_value)
    except json.JSONDecodeError as exc:
        raise CrawlerCredentialProfileError(
            f"Crawler credential environment value for {field_name} must be valid JSON."
        ) from exc


def _normalize_headers(raw_headers) -> dict[str, str]:
    if raw_headers is None:
        return {}
    if not isinstance(raw_headers, dict):
        raise CrawlerCredentialProfileError(
            "Crawler credential headers must be a JSON object."
        )

    headers = {}
    for raw_name, raw_value in raw_headers.items():
        name = str(raw_name or "").strip()
        value = str(raw_value or "").strip()
        if not name or not value:
            continue
        if "\r" in name or "\n" in name or "\r" in value or "\n" in value:
            raise CrawlerCredentialProfileError(
                "Crawler credential headers cannot contain newline characters."
            )
        if name.lower() in _FORBIDDEN_HEADER_NAMES:
            raise CrawlerCredentialProfileError(
                f"Crawler credential header is not allowed: {name}."
            )
        headers[name] = value
    return headers


def _normalize_cookies(raw_cookies, allowed_domains: list[str]) -> list[dict[str, Any]]:
    if raw_cookies is None:
        return []
    if isinstance(raw_cookies, dict):
        raw_cookies = [
            {"name": name, "value": value}
            for name, value in raw_cookies.items()
        ]
    if not isinstance(raw_cookies, list):
        raise CrawlerCredentialProfileError(
            "Crawler credential cookies must be a JSON object or list."
        )

    cookies = []
    for raw_cookie in raw_cookies:
        if not isinstance(raw_cookie, dict):
            raise CrawlerCredentialProfileError(
                "Each crawler credential cookie must be an object."
            )
        name = str(raw_cookie.get("name") or "").strip()
        value = str(raw_cookie.get("value") or "")
        if not name:
            raise CrawlerCredentialProfileError(
                "Crawler credential cookie name is required."
            )
        if any(character in name or character in value for character in ("\r", "\n", ";")):
            raise CrawlerCredentialProfileError(
                "Crawler credential cookies contain invalid characters."
            )

        cookie = {"name": name, "value": value}
        cookie_domain = normalize_domain(raw_cookie.get("domain"))
        if cookie_domain:
            if not any(
                domain_matches(cookie_domain, allowed_domain)
                or domain_matches(allowed_domain, cookie_domain)
                for allowed_domain in allowed_domains
            ):
                raise CrawlerCredentialProfileError(
                    f"Cookie domain is outside credential profile scope: {cookie_domain}."
                )
            cookie["domain"] = cookie_domain
        if raw_cookie.get("path"):
            cookie["path"] = str(raw_cookie["path"])
        if raw_cookie.get("secure") is not None:
            cookie["secure"] = bool(raw_cookie["secure"])
        if raw_cookie.get("httpOnly") is not None:
            cookie["httpOnly"] = bool(raw_cookie["httpOnly"])
        if raw_cookie.get("sameSite"):
            cookie["sameSite"] = str(raw_cookie["sameSite"])
        cookies.append(cookie)
    return cookies


def resolve_crawler_credential_profile(
    config,
    profile_id: str | None,
    target_url: str,
) -> dict[str, Any]:
    normalized_id = str(profile_id or "").strip()
    if not normalized_id:
        return {}

    profile = next(
        (
            candidate
            for candidate in _configured_profiles(config)
            if str(candidate.get("id") or "").strip() == normalized_id
        ),
        None,
    )
    if profile is None:
        raise CrawlerCredentialProfileError(
            f"Unknown crawler credential profile: {normalized_id}."
        )

    allowed_domains = [
        domain
        for domain in (
            normalize_domain(value)
            for value in (profile.get("allowed_domains") or [])
        )
        if domain
    ]
    target_domain = normalize_domain(urlparse(target_url).hostname)
    if not allowed_domains or not any(
        domain_matches(target_domain, domain)
        for domain in allowed_domains
    ):
        raise CrawlerCredentialProfileError(
            f"Crawler credential profile '{normalized_id}' is not allowed for target domain '{target_domain}'."
        )

    cookies = _normalize_cookies(
        _read_json_environment(profile, "cookies_env"),
        allowed_domains,
    )
    headers = _normalize_headers(
        _read_json_environment(profile, "headers_env")
    )
    if not cookies and not headers:
        raise CrawlerCredentialProfileError(
            f"Crawler credential profile is not configured: {normalized_id}."
        )

    return {
        "id": normalized_id,
        "allowed_domains": allowed_domains,
        "cookies": cookies,
        "headers": headers,
    }
