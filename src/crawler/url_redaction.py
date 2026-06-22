import re
from urllib.parse import urlsplit, urlunsplit


_HTTP_URL_PATTERN = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)


def redact_url_for_logs(url: str | None) -> str | None:
    """Return a diagnostic-safe URL without credentials, query, or fragment."""
    if not url:
        return None
    value = str(url)
    try:
        parsed = urlsplit(value)
        hostname = parsed.hostname or ""
        if not parsed.scheme or not hostname:
            return parsed.path or "<redacted-url>"
        safe_host = f"[{hostname}]" if ":" in hostname else hostname
        try:
            port = parsed.port
        except ValueError:
            port = None
        netloc = f"{safe_host}:{port}" if port else safe_host
        return urlunsplit((parsed.scheme, netloc, parsed.path, "", ""))
    except (TypeError, ValueError):
        return "<redacted-url>"


def redact_text_for_logs(value: object) -> str:
    """Remove sensitive URL components from free-form log or diagnostic text."""
    text = str(value or "")

    def replace(match: re.Match) -> str:
        candidate = match.group(0)
        trailing = ""
        while candidate and candidate[-1] in ".,;:)]}":
            trailing = candidate[-1] + trailing
            candidate = candidate[:-1]
        return f"{redact_url_for_logs(candidate)}{trailing}"

    return _HTTP_URL_PATTERN.sub(replace, text)
