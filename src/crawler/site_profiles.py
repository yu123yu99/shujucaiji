from typing import Any
from urllib.parse import urlparse


class CrawlerSiteProfileError(ValueError):
    pass


def _configured_profiles(config) -> list[dict[str, Any]]:
    profiles = config.get("crawler.site_profiles", []) or []
    if not isinstance(profiles, list):
        raise CrawlerSiteProfileError("crawler.site_profiles must be a list.")
    return [profile for profile in profiles if isinstance(profile, dict)]


PUBLIC_PROFILE_CONFIG_FIELDS = (
    "browser_fallback",
    "pagination",
    "dom_selectors",
    "media_filters",
    "network",
    "quality_filter",
    "archive",
    "source_page_url",
    "preflight_summary",
)


def _public_profile_payload(profile: dict[str, Any], *, source: str) -> dict[str, Any]:
    profile_id = str(profile.get("id") or profile.get("profile_id") or "").strip()
    if not profile_id:
        return {}
    payload = {
        "id": profile_id,
        "label": str(profile.get("label") or profile_id),
        "description": str(profile.get("description") or ""),
        "domain": str(profile.get("domain") or ""),
        "source": str(profile.get("source") or source),
    }
    profile_config = profile.get("config") if isinstance(profile.get("config"), dict) else profile
    for field_name in PUBLIC_PROFILE_CONFIG_FIELDS:
        if field_name in profile_config:
            payload[field_name] = profile_config[field_name]
    return payload


def list_public_crawler_profiles(config, db=None) -> list[dict[str, Any]]:
    public_profiles = []
    for profile in _configured_profiles(config):
        public_profile = _public_profile_payload(profile, source="config")
        if public_profile:
            public_profiles.append(public_profile)
    if db is not None and hasattr(db, "list_crawler_site_profiles"):
        for profile in db.list_crawler_site_profiles():
            public_profile = _public_profile_payload(profile, source="database")
            if public_profile:
                public_profiles.append(public_profile)
    return public_profiles


def _profile_allowed_for_target(profile: dict[str, Any], target_url: str | None) -> bool:
    domain = str(profile.get("domain") or "").strip().lower().rstrip(".")
    if not domain or not target_url:
        return True
    target_hostname = str(urlparse(target_url).hostname or "").lower().rstrip(".")
    return target_hostname == domain or target_hostname.endswith(f".{domain}")


def _profile_domain_specificity(profile: dict[str, Any]) -> int:
    domain = str(profile.get("domain") or "").strip().lower().rstrip(".")
    return len(domain.split(".")) if domain else 0


def _profile_has_declared_domain(profile: dict[str, Any]) -> bool:
    return bool(str(profile.get("domain") or "").strip().rstrip("."))


def _profile_to_config_payload(profile: dict[str, Any]) -> dict[str, Any]:
    config_payload = dict(profile.get("config") or profile)
    profile_id = str(profile.get("id") or profile.get("profile_id") or "").strip()
    if profile_id:
        config_payload.setdefault("id", profile_id)
    config_payload.setdefault("label", profile.get("label") or profile_id)
    config_payload.setdefault("description", profile.get("description") or "")
    config_payload.setdefault("domain", profile.get("domain") or "")
    config_payload.setdefault("source", profile.get("source") or "config")
    return config_payload


def _find_matching_crawler_site_profile(config, db=None, target_url: str | None = None) -> dict[str, Any]:
    if not target_url:
        return {}
    candidates: list[dict[str, Any]] = []
    for profile in _configured_profiles(config):
        if profile.get("enabled", True) is False:
            continue
        if not _profile_has_declared_domain(profile):
            continue
        if _profile_allowed_for_target(profile, target_url):
            candidates.append(profile)

    if db is not None and hasattr(db, "list_crawler_site_profiles"):
        for profile in db.list_crawler_site_profiles():
            if not profile.get("enabled", True):
                continue
            if not _profile_has_declared_domain(profile):
                continue
            if _profile_allowed_for_target(profile, target_url):
                candidates.append(profile)

    if not candidates:
        return {}
    selected = sorted(
        candidates,
        key=lambda profile: (
            _profile_domain_specificity(profile),
            str(profile.get("updated_at") or ""),
            str(profile.get("id") or profile.get("profile_id") or ""),
        ),
        reverse=True,
    )[0]
    return _profile_to_config_payload(selected)


def resolve_crawler_site_profile(
    config,
    profile_id: str | None,
    db=None,
    target_url: str | None = None,
) -> dict[str, Any]:
    normalized_id = str(profile_id or "").strip()
    if not normalized_id:
        if config.get("crawler.site_profile_auto_apply", True) is False:
            return {}
        return _find_matching_crawler_site_profile(
            config,
            db=db,
            target_url=target_url,
        )

    for profile in _configured_profiles(config):
        if str(profile.get("id") or "").strip() == normalized_id:
            return profile

    if db is not None and hasattr(db, "get_crawler_site_profile"):
        db_profile = db.get_crawler_site_profile(normalized_id)
        if db_profile:
            if not db_profile.get("enabled", True):
                raise CrawlerSiteProfileError(f"Crawler site profile is disabled: {normalized_id}")
            if not _profile_allowed_for_target(db_profile, target_url):
                raise CrawlerSiteProfileError(
                    f"Crawler site profile {normalized_id} is not allowed for this target domain."
                )
            return _profile_to_config_payload(db_profile)

    raise CrawlerSiteProfileError(f"Unknown crawler site profile: {normalized_id}")


def build_site_profile_overrides(profile: dict[str, Any]) -> dict[str, Any]:
    overrides: dict[str, Any] = {}
    if not profile:
        return overrides

    browser_fallback = profile.get("browser_fallback")
    if isinstance(browser_fallback, dict):
        fb_field_to_config_key = {
            "enabled": "crawler.browser_fallback.enabled",
            "prefer_browser": "crawler.browser_fallback.prefer_browser",
            "timeout_ms": "crawler.browser_fallback.timeout_ms",
            "wait_until": "crawler.browser_fallback.wait_until",
            "scroll_steps": "crawler.browser_fallback.scroll_steps",
            "scroll_pause_ms": "crawler.browser_fallback.scroll_pause_ms",
            "stealth_mode": "crawler.browser_fallback.stealth_mode",
            "auto_interact": "crawler.browser_fallback.auto_interact",
            "include_frames": "crawler.browser_fallback.include_frames",
            "response_sniff_enabled": "crawler.browser_fallback.response_sniff_enabled",
            "max_candidate_attempts": "crawler.browser_fallback.max_candidate_attempts",
            "click_steps": "crawler.browser_fallback.click_steps",
            "click_selectors": "crawler.browser_fallback.click_selectors",
        }
        for field_name, config_key in fb_field_to_config_key.items():
            if field_name in browser_fallback:
                overrides[config_key] = browser_fallback[field_name]

    pagination = profile.get("pagination")
    if isinstance(pagination, dict):
        pag_field_to_config_key = {
            "enabled": "crawler.pagination.enabled",
            "max_pages": "crawler.pagination.max_pages",
        }
        for field_name, config_key in pag_field_to_config_key.items():
            if field_name in pagination:
                overrides[config_key] = pagination[field_name]

    if "cookies" in profile:
        overrides["crawler.request_cookies"] = profile.get("cookies") or []
    if "dom_selectors" in profile:
        overrides["crawler.request_dom_selectors"] = profile.get("dom_selectors") or []
    if "media_filters" in profile:
        overrides["crawler.request_media_filters"] = profile.get("media_filters") or []

    network = profile.get("network")
    if isinstance(network, dict):
        network_field_to_config_key = {
            "max_redirects": "crawler.security.max_redirects",
            "max_html_bytes": "crawler.security.max_html_bytes",
            "max_image_bytes": "crawler.security.max_image_bytes",
            "max_video_bytes": "crawler.security.max_video_bytes",
        }
        for field_name, config_key in network_field_to_config_key.items():
            if field_name in network:
                overrides[config_key] = network[field_name]

    quality_filter = profile.get("quality_filter")
    if isinstance(quality_filter, dict):
        quality_field_to_config_key = {
            "enabled": "crawler.quality_filter.enabled",
            "mode": "crawler.quality_filter.mode",
            "min_width": "crawler.quality_filter.min_width",
            "min_height": "crawler.quality_filter.min_height",
            "max_aspect_ratio": "crawler.quality_filter.max_aspect_ratio",
            "blur_threshold": "crawler.quality_filter.blur_threshold",
            "entropy_threshold": "crawler.quality_filter.entropy_threshold",
        }
        for field_name, config_key in quality_field_to_config_key.items():
            if field_name in quality_filter:
                overrides[config_key] = quality_filter[field_name]

    archive = profile.get("archive")
    if isinstance(archive, dict):
        archive_field_to_config_key = {
            "metadata_enabled": "crawler.archive.metadata_enabled",
            "prefer_smallest_video": "crawler.archive.prefer_smallest_video",
            "max_candidate_files": "crawler.archive.max_candidate_files",
        }
        for field_name, config_key in archive_field_to_config_key.items():
            if field_name in archive:
                overrides[config_key] = archive[field_name]

    return overrides
