from urllib.parse import urlparse, urlunparse


def apply_media_referer(
    config,
    headers: dict,
    source_page_url: str | None,
    media_url: str | None,
) -> None:
    """Add a privacy-conscious Referer for media requests when configured."""
    if not config.get("crawler.send_media_referer"):
        return
    if not source_page_url or not media_url or "Referer" in headers:
        return

    try:
        source = urlparse(source_page_url)
        media = urlparse(media_url)
        source_netloc = _safe_netloc(source)
        media_netloc = _safe_netloc(media)
    except ValueError:
        return

    if (
        source.scheme not in {"http", "https"}
        or media.scheme not in {"http", "https"}
        or not source_netloc
        or not media_netloc
    ):
        return

    same_origin = (
        source.scheme.lower(),
        source_netloc.lower(),
    ) == (
        media.scheme.lower(),
        media_netloc.lower(),
    )
    referer_path = source.path or "/" if same_origin else "/"
    headers["Referer"] = urlunparse(
        (source.scheme, source_netloc, referer_path, "", "", "")
    )


def _safe_netloc(parsed_url) -> str:
    if parsed_url.username or parsed_url.password or not parsed_url.hostname:
        return ""

    hostname = parsed_url.hostname
    if ":" in hostname:
        hostname = f"[{hostname}]"

    port = parsed_url.port
    default_port = 80 if parsed_url.scheme == "http" else 443
    if port and port != default_port:
        return f"{hostname}:{port}"
    return hostname
