import json
import os
import re
import time
from typing import Any
from urllib.parse import urlparse

from cryptography.fernet import Fernet, InvalidToken

from src.crawler.credential_profiles import domain_matches, normalize_domain


PROFILE_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
PUBLIC_METADATA_FIELDS = (
    "id",
    "label",
    "allowed_domains",
    "enabled",
    "source",
    "created_at",
    "updated_at",
    "last_verified_at",
    "last_verification_status",
)


class CrawlerSessionVaultError(ValueError):
    pass


class SessionProfileNotFoundError(CrawlerSessionVaultError):
    pass


class SessionProfileDisabledError(CrawlerSessionVaultError):
    pass


class SessionProfileScopeError(CrawlerSessionVaultError):
    pass


def _normalized_domains(raw_domains: Any) -> list[str]:
    if not isinstance(raw_domains, list):
        raise SessionProfileScopeError("allowed_domains must be a list.")
    domains = []
    for raw_domain in raw_domains:
        domain = normalize_domain(raw_domain)
        if not domain:
            raise SessionProfileScopeError("allowed_domains contains an empty domain.")
        if domain not in domains:
            domains.append(domain)
    if not domains:
        raise SessionProfileScopeError("At least one allowed domain is required.")
    return domains


def _domain_in_scope(domain: str, allowed_domains: list[str]) -> bool:
    return any(domain_matches(domain, allowed) for allowed in allowed_domains)


def _validate_storage_state(
    storage_state: Any,
    allowed_domains: list[str],
    max_state_bytes: int,
) -> dict[str, Any]:
    if not isinstance(storage_state, dict):
        raise CrawlerSessionVaultError("Playwright storage_state must be a JSON object.")

    try:
        encoded = json.dumps(
            storage_state,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise CrawlerSessionVaultError(
            "Playwright storage_state must contain JSON-compatible values."
        ) from exc
    if len(encoded) > max_state_bytes:
        raise CrawlerSessionVaultError(
            f"Playwright storage_state exceeds {max_state_bytes} bytes."
        )

    cookies = storage_state.get("cookies", [])
    origins = storage_state.get("origins", [])
    if not isinstance(cookies, list) or not isinstance(origins, list):
        raise CrawlerSessionVaultError(
            "Playwright storage_state cookies and origins must be lists."
        )

    for cookie in cookies:
        if not isinstance(cookie, dict):
            raise CrawlerSessionVaultError("storage_state contains an invalid cookie.")
        cookie_domain = normalize_domain(cookie.get("domain"))
        if not cookie_domain:
            raise CrawlerSessionVaultError(
                "storage_state contains a cookie without a domain."
            )
        if not _domain_in_scope(cookie_domain, allowed_domains):
            raise SessionProfileScopeError(
                f"Cookie domain {cookie_domain} is outside the declared session scope."
            )

    for origin_entry in origins:
        if not isinstance(origin_entry, dict):
            raise CrawlerSessionVaultError("storage_state contains an invalid origin.")
        origin = str(origin_entry.get("origin") or "").strip()
        parsed = urlparse(origin)
        origin_domain = normalize_domain(parsed.hostname)
        if parsed.scheme not in {"http", "https"} or not origin_domain:
            raise CrawlerSessionVaultError(
                f"storage_state contains an invalid origin: {origin or '<empty>'}"
            )
        if not _domain_in_scope(origin_domain, allowed_domains):
            raise SessionProfileScopeError(
                f"Origin domain {origin_domain} is outside the declared session scope."
            )

    return json.loads(encoded.decode("utf-8"))


def storage_state_cookies_for_http(
    storage_state: dict[str, Any],
    target_url: str,
) -> list[dict[str, Any]]:
    parsed = urlparse(target_url)
    target_domain = normalize_domain(parsed.hostname)
    target_path = parsed.path or "/"
    is_secure = parsed.scheme.lower() == "https"
    now = time.time()
    cookies = []
    for raw_cookie in storage_state.get("cookies", []):
        if not isinstance(raw_cookie, dict):
            continue
        cookie_domain = normalize_domain(raw_cookie.get("domain"))
        if not cookie_domain or not domain_matches(target_domain, cookie_domain):
            continue
        cookie_path = str(raw_cookie.get("path") or "/")
        if not target_path.startswith(cookie_path):
            continue
        if raw_cookie.get("secure") and not is_secure:
            continue
        expires = raw_cookie.get("expires")
        if isinstance(expires, (int, float)) and expires > 0 and expires <= now:
            continue
        name = str(raw_cookie.get("name") or "").strip()
        if not name or "value" not in raw_cookie:
            continue
        cookies.append(dict(raw_cookie))
    return cookies


class CrawlerSessionVault:
    def __init__(self, config, db):
        self.config = config
        self.db = db
        self.key_env = str(
            config.get(
                "crawler.session_vault.key_env",
                "CRAWLER_SESSION_VAULT_KEY",
            )
        ).strip()
        self.max_state_bytes = int(
            config.get(
                "crawler.session_vault.max_state_bytes",
                1024 * 1024,
            )
        )

    def _validate_profile_id(self, profile_id: str) -> str:
        normalized = str(profile_id or "").strip()
        if not PROFILE_ID_PATTERN.fullmatch(normalized):
            raise CrawlerSessionVaultError(
                "Session profile id must use 1-64 letters, digits, underscores, or hyphens."
            )
        return normalized

    def _fernet(self) -> Fernet:
        raw_key = os.environ.get(self.key_env, "").strip()
        if not raw_key:
            raise CrawlerSessionVaultError(
                f"Environment variable {self.key_env} is required for crawler sessions."
            )
        try:
            return Fernet(raw_key.encode("ascii"))
        except (ValueError, TypeError) as exc:
            raise CrawlerSessionVaultError(
                f"Environment variable {self.key_env} must contain a valid Fernet key."
            ) from exc

    def _read_profile(self, profile_id: str) -> dict[str, Any]:
        profile = self.db.get_crawler_session_profile(profile_id)
        if not profile:
            raise SessionProfileNotFoundError(
                f"Unknown crawler session profile: {profile_id}"
            )
        return profile

    @staticmethod
    def _public_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
        result = {}
        for field in PUBLIC_METADATA_FIELDS:
            value = metadata.get(field)
            if hasattr(value, "isoformat"):
                value = value.isoformat()
            result[field] = value
        return result

    def list_profiles(self) -> list[dict[str, Any]]:
        return [
            self._public_metadata(profile)
            for profile in self.db.list_crawler_session_profiles()
        ]

    def get_public_profile(self, profile_id: str) -> dict[str, Any]:
        normalized_id = self._validate_profile_id(profile_id)
        return self._public_metadata(self._read_profile(normalized_id))

    def save_imported_profile(
        self,
        *,
        profile_id: str,
        label: str,
        allowed_domains: list[str],
        storage_state: dict[str, Any],
        source: str = "import",
    ) -> dict[str, Any]:
        normalized_id = self._validate_profile_id(profile_id)
        normalized_domains = _normalized_domains(allowed_domains)
        validated_state = _validate_storage_state(
            storage_state,
            normalized_domains,
            self.max_state_bytes,
        )
        envelope = {
            "version": 1,
            "profile_id": normalized_id,
            "storage_state": validated_state,
        }
        encrypted = self._fernet().encrypt(
            json.dumps(
                envelope,
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8")
        )
        profile = self.db.upsert_crawler_session_profile(
            profile_id=normalized_id,
            label=str(label or normalized_id).strip() or normalized_id,
            allowed_domains=normalized_domains,
            encrypted_state=encrypted,
            source=str(source or "import"),
        )
        return self._public_metadata(profile)

    def load_for_target(
        self,
        profile_id: str,
        target_url: str,
    ) -> dict[str, Any]:
        normalized_id = self._validate_profile_id(profile_id)
        profile = self._read_profile(normalized_id)
        if not profile.get("enabled", True):
            raise SessionProfileDisabledError(
                f"Crawler session profile is disabled: {normalized_id}"
            )
        target_domain = normalize_domain(urlparse(target_url).hostname)
        allowed_domains = _normalized_domains(profile.get("allowed_domains"))
        if not target_domain or not _domain_in_scope(target_domain, allowed_domains):
            raise SessionProfileScopeError(
                f"Target domain {target_domain or '<empty>'} is outside the session scope."
            )
        try:
            decrypted = self._fernet().decrypt(profile["encrypted_state"])
            envelope = json.loads(decrypted.decode("utf-8"))
        except (InvalidToken, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise CrawlerSessionVaultError(
                f"Encrypted session state cannot be decrypted: {normalized_id}"
            ) from exc
        if (
            not isinstance(envelope, dict)
            or envelope.get("profile_id") != normalized_id
            or not isinstance(envelope.get("storage_state"), dict)
        ):
            raise CrawlerSessionVaultError(
                f"Encrypted session state is invalid: {normalized_id}"
            )
        return _validate_storage_state(
            envelope["storage_state"],
            allowed_domains,
            self.max_state_bytes,
        )

    def set_enabled(
        self,
        profile_id: str,
        enabled: bool,
    ) -> dict[str, Any]:
        normalized_id = self._validate_profile_id(profile_id)
        profile = self.db.set_crawler_session_profile_enabled(
            normalized_id,
            enabled,
        )
        if not profile:
            raise SessionProfileNotFoundError(
                f"Unknown crawler session profile: {normalized_id}"
            )
        return self._public_metadata(profile)

    def delete_profile(self, profile_id: str) -> None:
        normalized_id = self._validate_profile_id(profile_id)
        if not self.db.delete_crawler_session_profile(normalized_id):
            raise SessionProfileNotFoundError(
                f"Unknown crawler session profile: {normalized_id}"
            )
