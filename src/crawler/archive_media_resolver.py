import json
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from urllib.parse import quote, unquote, urlparse

from src.security.http_client import SafeHttpClient, close_response, read_text_limited


@dataclass
class ArchiveResolution:
    attempted: bool = False
    candidates: list[str] = field(default_factory=list)
    metadata_url: str | None = None
    error: str | None = None
    skipped_oversize_count: int = 0

    def diagnostics(self) -> dict:
        return {
            "attempted": self.attempted,
            "metadata_url": self.metadata_url,
            "candidate_count": len(self.candidates),
            "skipped_oversize_count": self.skipped_oversize_count,
            "error": self.error,
        }


class ArchiveMediaResolver:
    def __init__(self, config, http_client=None):
        self.config = config
        self.http_client = http_client or SafeHttpClient(config)

    def _extract_identifier(self, page_url: str) -> str | None:
        parsed = urlparse(page_url)
        hostname = str(parsed.hostname or "").lower().rstrip(".")
        allowed_hosts = self.config.get("crawler.archive.allowed_hosts", []) or []
        normalized_hosts = {
            str(host).lower().lstrip(".").rstrip(".")
            for host in allowed_hosts
            if str(host or "").strip()
        }
        if not any(
            hostname == host or hostname.endswith(f".{host}")
            for host in normalized_hosts
        ):
            return None

        prefix = str(
            self.config.get("crawler.archive.details_path_prefix", "/details/")
        )
        if not parsed.path.startswith(prefix):
            return None
        identifier = unquote(parsed.path[len(prefix):].split("/", 1)[0]).strip()
        return identifier or None

    @staticmethod
    def _file_size(file_entry: dict) -> int | None:
        try:
            return int(file_entry.get("size"))
        except (TypeError, ValueError):
            return None

    def resolve(self, page_url: str) -> ArchiveResolution:
        if not bool(self.config.get("crawler.archive.metadata_enabled", False)):
            return ArchiveResolution()

        identifier = self._extract_identifier(page_url)
        if not identifier:
            return ArchiveResolution()

        encoded_identifier = quote(identifier, safe="")
        metadata_template = str(
            self.config.get("crawler.archive.metadata_url_template")
        )
        download_template = str(
            self.config.get("crawler.archive.download_url_template")
        )
        metadata_url = metadata_template.format(identifier=encoded_identifier)
        result = ArchiveResolution(attempted=True, metadata_url=metadata_url)

        response = None
        try:
            response = self.http_client.get(metadata_url, stream=True)
            if response.status_code != 200:
                result.error = f"Archive metadata request returned HTTP {response.status_code}."
                return result
            payload = json.loads(
                read_text_limited(
                    response,
                    chunk_size=int(
                        self.config.get("crawler.download_chunk_size", 65536)
                    ),
                    max_bytes=int(
                        self.config.get("crawler.security.max_html_bytes")
                    ),
                )
            )
        except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
            result.error = str(exc)
            return result
        finally:
            if response is not None:
                close_response(response)

        if bool(payload.get("is_dark")):
            result.error = "Archive item requires authorization."
            return result

        allowed_extensions = {
            str(ext).lower()
            for ext in self.config.get(
                "crawler.archive.allowed_video_extensions",
                [],
            )
        }
        max_video_bytes = int(self.config.get("crawler.security.max_video_bytes"))
        eligible = []
        for file_entry in payload.get("files", []) or []:
            if not isinstance(file_entry, dict):
                continue
            name = str(file_entry.get("name") or "").strip()
            if not name or PurePosixPath(name).suffix.lower() not in allowed_extensions:
                continue
            size = self._file_size(file_entry)
            if size is not None and size > max_video_bytes:
                result.skipped_oversize_count += 1
                continue
            eligible.append((size, name))

        if bool(self.config.get("crawler.archive.prefer_smallest_video", True)):
            eligible.sort(
                key=lambda item: (
                    item[0] is None,
                    item[0] if item[0] is not None else 0,
                    item[1],
                )
            )

        max_candidates = int(
            self.config.get("crawler.archive.max_candidate_files", 3)
        )
        result.candidates = [
            download_template.format(
                identifier=encoded_identifier,
                filename=quote(name, safe=""),
            )
            for _, name in eligible[:max(0, max_candidates)]
        ]
        return result
